# agent-guardrails

**Safe write-action governance for autonomous agents — in ~250 lines, zero dependencies.**

Autonomous agents are great at *reading*. The risk is when they *write*: issuing
a payment, deleting records, deploying, mutating production data. `agent-guardrails`
sits between an agent's intent and the action, classifies how dangerous the action
is, and forces the right level of approval before anything runs.

It's the pattern most teams reinvent badly. This is the reusable version.

## What it does

Every action an agent proposes is classified into a tier:

- **Tier 1 — auto.** Read-only / safe operations run immediately.
- **Tier 2 — confirm.** Reversible, low-impact writes get a lightweight confirmation.
- **Tier 3 — human.** Sensitive domains (finance, auth, …), amounts over a threshold,
  irreversible actions, and bulk operations require explicit human approval (HITL).
- **deny.** Catastrophic destructive bulk operations are blocked outright.

**Safety guarantee:** you can configure away Tier 2 confirmations, but you can
**never** configure away a Tier 3 human approval. High-impact actions always
reach a human.

Every decision is written to a JSON-lines audit trail.

## Quick start

```python
from scripts.guardrails import Guardrails, ProposedAction, Operation, cli_approver

gr = Guardrails(approver=cli_approver, audit_path="audit.jsonl")

action = ProposedAction(
    name="Issue supplier payment",
    operation=Operation.EXECUTE,
    domain="finance",
    monetary_amount=4200.0,
    reversible=False,
)

if gr.authorize(action):
    pay_supplier(...)        # only runs if cleared
```

Or wrap an MCP tool / handler directly:

```python
@gr.guarded(lambda record_id, amount, **_: ProposedAction(
    name="Issue supplier payment", operation=Operation.EXECUTE,
    domain="finance", monetary_amount=amount, reversible=False))
def pay_supplier(record_id, amount):
    ...
```

## Run the demo

```bash
python scripts/guardrails.py
```

```
List inventory items             | T1 allow         | PROCEED
Update product description       | T2 confirm       | PROCEED
Issue supplier payment           | T3 require_human | PROCEED   (approved by human)
Recompute 312 payroll lines      | T3 require_human | STOP      (denied by human)
Purge 5000 archived records      | T3 deny          | STOP      (hard-blocked)
```

![the tier classifier deciding — T1 auto → T3 human → deny](assets/demo.png)

## Tuning

```python
from scripts.guardrails import Policy, Operation

Policy(
    always_human_domains=frozenset({"finance", "auth", "billing", "legal"}),
    monetary_threshold=100.0,
    bulk_threshold=25,
    hard_deny_bulk_delete=1000,   # None to disable
    auto_operations=frozenset({Operation.READ}),
)
```

## Pluggable approvers

`cli_approver` (terminal) and `deny_all_approver` (safe non-interactive default)
are bundled. For production, pass any callback `(action, result) -> bool` that
routes to Slack, a web approval flow, or email.

## Why it exists

Extracted from the governance layer of a production agentic ERP — an AI
assistant with 20+ governed write-actions — and generalized for reuse. Designed
to be small enough to read in one sitting and audit-friendly enough to pass a
security review (no external dependencies, no network calls, no eval).

## License

MIT.
