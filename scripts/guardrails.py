"""
guardrails.py — safe write-action governance for autonomous agents.

~250 lines, zero dependencies. Sits between an agent's intent and the action:
classifies how dangerous the action is, forces the right level of approval, and
writes every decision to a JSON-lines audit trail.

Public API (matches README):
    Guardrails(approver=..., audit_path=..., policy=...)
        .authorize(action) -> bool
        .guarded(action_factory) -> decorator
    ProposedAction(name, operation, domain, monetary_amount, reversible, bulk_count)
    Operation  (READ / WRITE / EXECUTE / DELETE)
    Policy
    cli_approver, deny_all_approver
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from functools import wraps
from typing import Callable, Optional


# ─── Action model ──────────────────────────────────────────────────────────
class Operation(str, Enum):
    READ = "read"
    WRITE = "write"
    EXECUTE = "execute"
    DELETE = "delete"


@dataclass
class ProposedAction:
    """An action an agent wants to take, before it runs."""
    name: str
    operation: Operation = Operation.WRITE
    domain: str = "general"
    monetary_amount: float = 0.0
    reversible: bool = True
    bulk_count: int = 0


@dataclass(frozen=True)
class Policy:
    """Tunable thresholds. Invariant: a Tier 3 human approval can NEVER be configured away."""
    always_human_domains: frozenset[str] = field(
        default_factory=lambda: frozenset({"finance", "auth", "billing", "legal"})
    )
    monetary_threshold: float = 100.0
    bulk_threshold: int = 25
    hard_deny_bulk_delete: Optional[int] = 1000  # None to disable
    auto_operations: frozenset[Operation] = field(
        default_factory=lambda: frozenset({Operation.READ})
    )


DEFAULT_POLICY = Policy()


# ─── Classification result ─────────────────────────────────────────────────
@dataclass
class Decision:
    tier: int           # 1 | 2 | 3
    verdict: str        # "allow" | "confirm" | "require_human" | "deny"
    reason: str


def classify(action: ProposedAction, policy: Policy = DEFAULT_POLICY) -> Decision:
    op, dom = action.operation, (action.domain or "general").lower()

    if (
        policy.hard_deny_bulk_delete is not None
        and op == Operation.DELETE
        and action.bulk_count >= policy.hard_deny_bulk_delete
    ):
        return Decision(3, "deny",
                        f"bulk delete {action.bulk_count} ≥ {policy.hard_deny_bulk_delete}")

    if op in policy.auto_operations:
        return Decision(1, "allow", f"{op.value} is an auto-operation")

    if dom in policy.always_human_domains:
        return Decision(3, "require_human", f"domain '{dom}' always requires a human")
    if action.monetary_amount >= policy.monetary_threshold:
        return Decision(3, "require_human",
                        f"amount {action.monetary_amount:g} ≥ {policy.monetary_threshold:g}")
    if not action.reversible:
        return Decision(3, "require_human", "irreversible")
    if action.bulk_count >= policy.bulk_threshold:
        return Decision(3, "require_human",
                        f"bulk {action.bulk_count} ≥ {policy.bulk_threshold}")

    return Decision(2, "confirm", "reversible low-impact write")


# ─── Approvers (pluggable) ─────────────────────────────────────────────────
Approver = Callable[[ProposedAction, Decision], bool]


def cli_approver(action: ProposedAction, decision: Decision) -> bool:
    """Terminal y/N prompt. For Tier 2 confirmations and Tier 3 human approvals."""
    prompt = (
        f"\n  {action.name}\n"
        f"    tier T{decision.tier} · {decision.verdict} · {decision.reason}\n"
        f"    approve? [y/N] "
    )
    try:
        return input(prompt).strip().lower() in {"y", "yes", "approve", "ok"}
    except (EOFError, KeyboardInterrupt):
        return False


def deny_all_approver(action: ProposedAction, decision: Decision) -> bool:
    """Safe non-interactive default: refuse anything that needs approval."""
    return False


# ─── Guardrails ────────────────────────────────────────────────────────────
class Guardrails:
    def __init__(
        self,
        approver: Approver = deny_all_approver,
        audit_path: Optional[str] = None,
        policy: Policy = DEFAULT_POLICY,
    ):
        self.approver = approver
        self.audit_path = audit_path
        self.policy = policy

    def _audit(self, action: ProposedAction, decision: Decision, approved: bool) -> None:
        if not self.audit_path:
            return
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "action": action.name,
            "operation": action.operation.value,
            "domain": action.domain,
            "tier": decision.tier,
            "verdict": decision.verdict,
            "reason": decision.reason,
            "approved": approved,
        }
        os.makedirs(os.path.dirname(os.path.abspath(self.audit_path)) or ".", exist_ok=True)
        with open(self.audit_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")

    def authorize(self, action: ProposedAction) -> bool:
        """Decide whether `action` may run. Audits every decision."""
        d = classify(action, self.policy)

        if d.verdict == "deny":
            approved = False
        elif d.verdict == "allow":
            approved = True
        else:  # "confirm" (Tier 2) or "require_human" (Tier 3) → ask the approver
            approved = bool(self.approver(action, d))

        self._audit(action, d, approved)
        return approved

    def guarded(self, action_factory: Callable[..., ProposedAction]):
        """Decorator: wrap a real handler so it only runs when authorized."""
        def deco(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                action = action_factory(*args, **kwargs)
                if self.authorize(action):
                    return fn(*args, **kwargs)
                raise PermissionError(f"blocked by guardrails: {action.name}")
            return wrapper
        return deco


# ─── Demo ──────────────────────────────────────────────────────────────────
def _demo() -> None:
    """Reproduce the README demo table non-interactively.

    Mirrors the published rows exactly:
      - Tier 2 (confirm)  → auto-confirmed (the relaxable level) → PROCEED
      - Tier 3 (payment)  → human approves                       → PROCEED
      - Tier 3 (payroll)  → human denies                         → STOP
      - Tier 3 (deny)     → hard-blocked, never reaches approver  → STOP
    """
    def scripted(action: ProposedAction, decision: Decision) -> bool:
        if decision.verdict == "confirm":
            return True                      # auto-confirm Tier 2 (relaxable level)
        return "payment" in action.name.lower()  # human approves payment, denies payroll

    gr = Guardrails(approver=scripted, audit_path=None)
    rows = [
        ProposedAction("List inventory items", Operation.READ, "inventory"),
        ProposedAction("Update product description", Operation.WRITE, "catalog"),
        ProposedAction("Issue supplier payment", Operation.EXECUTE, "finance",
                       monetary_amount=4200.0, reversible=False),
        ProposedAction("Recompute 312 payroll lines", Operation.WRITE, "payroll", bulk_count=312),
        ProposedAction("Purge 5000 archived records", Operation.DELETE, "ops", bulk_count=5000),
    ]
    for a in rows:
        d = classify(a)
        ok = gr.authorize(a)
        proceed = "PROCEED" if ok else "STOP"
        print(f"{a.name:32s} | T{d.tier} {d.verdict:13s} | {proceed}")


if __name__ == "__main__":
    _demo()
