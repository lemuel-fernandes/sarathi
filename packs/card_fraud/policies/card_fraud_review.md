# Card fraud review policy

Policy ID: CRD-FRD-001
Version: 1.0
Owner: Risk operations

## Risk bands

The fraud model produces a probability for each transaction. The decision bands
are:

- High risk at 0.95 or above: open a high-priority case, notify the on-call
  analyst, and review before settlement.
- Elevated risk from 0.80 to 0.95: open a normal-priority case for review during
  the current shift.
- Clear below 0.80: no case. The transaction remains monitored.

The 0.80 and 0.95 thresholds are initial values. They must be recalibrated on the
institution's own portfolio, alert capacity, and measured false-positive cost
before production use.

## Evidence

A reviewer must see the transaction amount, the anonymized model features that
drove the score, and the transaction timestamp before deciding. Feature
contributions are recorded on the case as reason codes.

The public dataset does not include card, customer, merchant, or device
identifiers. Investigation is limited to the transaction record and portfolio
velocity features. A deployment with first-party data should add those entities
and their evidence tools.

## Decisions

A reviewer can accept the transaction, block it, or request more information.
Blocking a transaction is a state-changing action and requires approval from a
second reviewer. Rejections require a written reason.

## Data handling

The model features are PCA components published with the dataset. They cannot be
interpreted as business attributes. Any production model must use features that
risk and compliance teams can explain to customers and auditors.

## Model monitoring

Track precision, recall, alert volume, and score distribution by day. Review the
threshold when the alert volume exceeds analyst capacity or when precision falls
below the agreed floor. Retrain on a rolling window and keep the previous model
available for rollback.
