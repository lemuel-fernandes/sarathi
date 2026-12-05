# Agents and approvals

Case investigation is configuration-driven. Packs declare agents, an ordered
tool plan, and an optional escalation rule. The runtime executes read-only tools
and turns a matched escalation into an approval request; it never performs a
state-changing action directly.

## Configuration

```yaml
agents:
  - name: fraud_investigator
    role: specialist
    max_steps: 6
    policy: policies/fraud_review.md
    tools:
      - get_transaction
      - list_merchant_transactions
      - list_device_events
      - freeze_device
    plan:
      - tool: get_transaction
        result: transaction
        args:
          transaction_id: "$entity_id"
      - tool: list_merchant_transactions
        result: merchant
        args:
          merchant_id: "$transaction.merchant_id"
      - tool: list_device_events
        result: device
        args:
          device_id: "$transaction.device_id"
    escalation:
      tool: freeze_device
      args:
        device_id: "$device.device.device_id"
      when:
        - path: device.device.is_rooted
          equals: true
        - path: transaction.amount_paise
          gte: 5000000
      reason: "Rooted device and high-value payment meet the review policy."
```

Plan arguments are resolved from the case (`$entity_id`) or from earlier tool
results (`$transaction.merchant_id`). A step can store its result under a name
for later steps. The plan is capped by `max_steps`, and every plan tool must be
declared in `tools`.

Escalation conditions support equality and numeric `gte`. An escalation tool
must be declared and must require approval. If no escalation matches, the case
stays in review with a manual-review recommendation. If required evidence is
missing, the recommendation is `request_information`.

## Tools

`tools/tools.yaml` declares each tool's read-only status and approval
requirement. Write tools must require approval; loading a tool config that
violates this fails. The payments tools read generated pack data:

| Tool | Access |
| --- | --- |
| `get_transaction` | Read one transaction |
| `list_merchant_transactions` | Read recent merchant transactions |
| `list_device_events` | Read a device record and its recent events |
| `freeze_device` | Write, requires approval |

The data store indexes `events.jsonl`, `devices.jsonl`, and `merchants.jsonl`
from `data/packs/<pack>/`. Missing data is reported as a failed evidence step,
not an unhandled error.

## Investigation

`POST /v1/cases/{case_id}/investigate` runs the first specialist agent that has
a plan. It executes the plan, retrieves the two most relevant policy sections,
records evidence and citations on the case, and recommends one of:

- `freeze_device` when the escalation rule matches
- `manual_review` when the plan succeeds and no escalation matches
- `request_information` when evidence cannot be loaded

A matched escalation creates a pending approval and moves the case to
`awaiting_approval`. The investigation, citations, and recommendation are kept
on the case. An audit entry records the agent, recommendation, step count, and
citation count.

## Approvals

`GET /v1/approvals` lists tenant approvals. `POST
/v1/approvals/{approval_id}/decision` accepts:

```json
{"approved": true, "actor": "reviewer@example.com", "reason": "confirmed"}
```

Rejections require a reason of at least 10 characters. An approval can be
decided once. Approval executes the write tool, resolves the case, and appends
an audit entry. Rejection returns the case to `in_review`.

Approvals and cases are tenant-scoped. Both use the configured persistence
backend; see [docs/persistence.md](docs/persistence.md).

## Retrieval

Policy retrieval splits pack Markdown on level-two headings, extracts the
`Policy ID`, and ranks sections by token overlap with the case band, reason
features, agent policy name, and a review query. It returns structured excerpts
with document id, section, and text.

The default backend is deterministic lexical retrieval. Set
`SARATHI_POLICY_BACKEND=qdrant` to index policy chunks in Qdrant over its HTTP
API. The Qdrant adapter uses a hashing embedder: tokens are hashed into a fixed
128-dimensional signed vector and cosine-ranked. The collection for a pack is
rebuilt when the pack is first used, so a long-running process picks up policy
edits after restart.

Compose starts Qdrant and points the API at it. The adapter needs no native
gRPC client, so it runs on hosts with strict DLL policies. See
`core/policies/qdrant.py` and `docs/observability.md` for service URLs.

## Limits

- The planner is deterministic and follows the configured plan; it is not a
  free-form model.
- Policy retrieval is lexical and English-only.
- Cases and approvals can be SQL-backed; device freeze state is in memory.
- There is no queue, retry policy, or scheduler for investigations yet.
