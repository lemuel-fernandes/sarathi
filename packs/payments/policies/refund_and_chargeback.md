# Refund and chargeback policy

Policy ID: PAY-REF-001
Version: 1.0
Owner: Payments operations
Status: Synthetic policy for development

## Scope

This policy covers UPI merchant payments processed under the payments pack.

## Reconciliation

A payment marked failed must be reconciled within 2 business hours. If the
debit is confirmed but the merchant did not receive the credit, operations must
initiate an auto-reversal to the payer account.

## Refunds

A successful payment can be refunded within 7 calendar days of the transaction.
The refund must not exceed the original amount. Partial refunds are allowed.
Refunds after 7 days require manual review and a documented reason.

## Chargebacks

A payer can raise a chargeback within 30 days of the transaction. The merchant
has 5 business days to respond with evidence. If no response is received, the
case is decided in favour of the payer.

## Holds

A payment can be held for review when it meets any fraud review trigger in
PAY-FRD-002. Held amounts must be released or confirmed within 24 hours.
