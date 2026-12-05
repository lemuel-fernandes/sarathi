# Fraud review policy

Policy ID: PAY-FRD-002
Version: 1.0
Owner: Risk operations
Status: Synthetic policy for development

## Review triggers

A payment requires manual review when any of the following is true:

1. The amount is INR 50,000 or more and the device is rooted.
2. The payer has 3 or more failed payments within 1 hour.
3. The payer uses 4 or more distinct devices within 24 hours.
4. The payment occurs between 00:00 and 04:59 IST and is INR 5,000 or more.

## Evidence

A reviewer must see the transaction record, the payer's recent payment count,
the devices linked to the payer, and the merchant's account age before deciding.

## Decisions

A reviewer can approve the payment, reject it, or request more information.
Rejecting a payment requires a reason of at least 10 characters.

## Device actions

Freezing a device blocks new payments from that device. This action changes
state and requires explicit approval. A freeze can be lifted by risk operations
after review.

## Thresholds

The thresholds in this document are demonstration values. Production thresholds
must be set from measured model performance and reviewed by risk operations.
