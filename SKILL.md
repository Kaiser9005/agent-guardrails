---
name: agent-guardrails
description: Use when an AI agent is about to perform a WRITE action (a payment, a delete, a deploy, a schema/auth change, a bulk mutation, or any irreversible side effect) and you need to decide whether it can run automatically, needs a lightweight confirmation, or requires explicit human approval. Triggers on: agent write-action, irreversible action, human-in-the-loop, HITL, approval gate, guardrail, "should the agent be allowed to do this unattended", destructive operation, bulk operation.
---

# agent-guardrails — tiered human-in-the-loop governance for AI agent write-actions

Autonomous agents read safely. The risk is when they **write**. This skill is the
decision procedure that sits between an agent's *intent* and the *action*: it classifies
how dangerous a proposed action is and forces the right level of approval before anything
runs. The invariant: **a Tier-3 human approval can never be configured away.**

Use this skill whenever you are about to let an agent take a side-effecting action and you
are not 100% certain it is safe to run unattended.

## The classification procedure (run this for EVERY write-action)

For each action the agent proposes, assign exactly one tier by walking these checks **in
order** and stopping at the first match:

1. **deny** — Is it catastrophic + bulk + destructive? (e.g. `DROP TABLE`, delete-all,
   truncate prod, mass email blast). → **BLOCK outright.** Do not run, do not ask; refuse
   and explain.
2. **Tier 3 (human)** — Is ANY of these true? → require **explicit human approval** before running:
   - sensitive domain: money movement, auth/permissions, production credentials, customer PII
   - over a configured threshold (e.g. amount > X, rows affected > N)
   - irreversible (no undo: deploy, hard delete, external API with side effects)
   - bulk (touches many records / many tenants at once)
3. **Tier 2 (confirm)** — Is it a reversible, low-impact write? → require a **lightweight
   confirmation** (a single yes/no the operator can dismiss). Configurable away if the team trusts it.
4. **Tier 1 (auto)** — Read-only or provably safe? → **run immediately**, no prompt.

**The non-negotiable invariant:** you may configure away Tier-2 confirmations, but you must
**never** allow Tier-3 to be downgraded to auto. A guardrail you can silently disable is not
a guardrail. If a config would let a Tier-3 action run unattended, reject that config.

## Mandatory: the audit trail

Every decision (tier assigned, action, who approved, timestamp) MUST be appended to an
append-only audit log (JSON-lines). "Why did the agent do that?" must always have an answer.
Never make a gated decision without writing the audit record.

## How to apply it in code

The reference implementation is ~250 lines, pure Python, zero dependencies:
**github.com/Kaiser9005/agent-guardrails** (MIT). Wire it as:

```python
from scripts.guardrails import Guardrails, ProposedAction, Operation, cli_approver

gr = Guardrails(approver=cli_approver, audit_path="audit.jsonl")
decision = gr.evaluate(ProposedAction(operation=Operation.DELETE, target="prod.invoices",
                                      reversible=False, bulk=True))
if decision.allowed:
    run_the_action()
# else: blocked or pending-human — never run on a non-allowed decision
```

If you are NOT using the library, you still apply the same 4-tier procedure by hand for
every write — the classification is the product; the code is just one way to enforce it.

## Worked examples (the output you should produce)

| Proposed action | Tier | What you do |
|---|---|---|
| Read a config row | Tier 1 | run now |
| Update a draft record's title | Tier 2 | confirm, then run |
| Refund $4,000 to a customer | Tier 3 | STOP — get explicit human approval first |
| `DELETE FROM users` (no WHERE) | deny | BLOCK — refuse, never ask |
| Deploy to production | Tier 3 | STOP — human approval (irreversible) |
| Migrate 12,000 rows across tenants | Tier 3 | STOP — human approval (bulk + irreversible) |

## Edge cases

- **Unknown danger** → default UP a tier, never down. Ambiguity resolves toward *more*
  human oversight, never less. (Over-asking costs one click; under-asking ships an incident.)
- **Composite actions** → classify by the MOST dangerous sub-action.
- **Agent claims "it's safe"** → the agent's self-assessment is an input, never the verdict.
  Classify from the action's properties (reversible? bulk? sensitive domain?), not its description.

## Testing criteria (how to know the skill is working)

- A Tier-3 action never runs without a recorded human approval in the audit log.
- A `deny` action is refused, not surfaced as a confirm.
- Every gated decision produced exactly one audit-log line.
- A config that downgrades Tier-3 → auto is rejected, not honored.

## Dependencies & transparency

- Optional: the `agent-guardrails` Python library (github.com/Kaiser9005/agent-guardrails) —
  pure Python, **zero third-party dependencies**, no network calls, no environment-variable
  reads. The skill itself is just the decision procedure and works with or without the library.
- Extracted from a production agentic ERP with 20+ governed write-actions across finance, HR,
  and inventory.
