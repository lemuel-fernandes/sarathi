# Pack evaluations

Each pack can ship seed cases under `evals/cases.yaml`. The runner checks policy
retrieval against expected citation ids and out-of-scope refusals.

```yaml
cases:
  - id: refund_window
    input: "What is the refund window for a failed UPI payment?"
    expected_citations:
      - PAY-REF-001
  - id: out_of_scope
    input: "What is the interest rate on a home loan?"
    expect_refusal: true
```

Run:

```sh
make eval
python -m evals.runner --json
```

The command exits non-zero when a case fails. Retrieval uses token overlap after
removing common stopwords, so an out-of-scope question with no domain terms
returns no citations.

The payments pack currently passes all three seed cases:

```
pass payments/refund_window: matched citations
pass payments/rooted_device_review: matched citations
pass payments/out_of_scope: refused out-of-scope query
```

## Limits

- The seed set is small and tests retrieval, not answer quality or tool use.
- There is no LLM-judged suite, adversarial set, or regression dashboard yet.
- Citation expectations are document ids, not section ids.
