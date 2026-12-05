# Card fraud pack

Real, anonymized credit-card transactions with fraud labels, used to demonstrate
the platform on public data rather than generated records.

## Source

The dataset was collected and analyzed in a research collaboration between
Worldline and the Machine Learning Group of the Université Libre de Bruxelles.
It contains transactions made by European cardholders in September 2013:
284,807 transactions, of which 492 are fraudulent (0.172%).

Kaggle page: https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud

The scripted download uses the public Zenodo mirror:

- Record: https://doi.org/10.5281/zenodo.7395559
- MD5: `e90efcb83d69faf99fcab8b0255024de`

Citation:

> Andrea Dal Pozzolo, Olivier Caelen, Reid A. Johnson, and Gianluca Bontempi.
> Calibrating Probability with Undersampling for Unbalanced Classification.
> IEEE Symposium on Computational Intelligence and Data Mining, 2015.

The data is distributed for research use. Review the source terms before
redistributing it. The repository does not commit the dataset.

## Fields

The dataset is PCA-transformed for confidentiality. `Time` is seconds since the
first transaction, `Amount` is in euros, and `Class` is the fraud label. V1 to V28
are the principal components; they are not interpretable business attributes.

Conversion to platform events keeps the real values and adds only identifiers
and a normalized timeline:

| Event field | Source |
| --- | --- |
| `transaction_id` | Row number, formatted `txn_000000000001` |
| `occurred_at` | `2013-09-01T00:00:00Z` plus the real `Time` offset |
| `amount_eur` | `Amount` |
| `v1` to `v28` | `V1` to `V28` |
| `event_id` | Row number, formatted as a 32-hex event id |

The original calendar date and cardholder identities are not published, so the
timeline preserves real relative timing but not the true wall-clock date. Time
of day and customer-level history cannot be recovered.

## Features

| Feature | Meaning |
| --- | --- |
| `amount_eur` | Transaction value |
| `txn_count_1h`, `amount_sum_1h` | Portfolio transactions and value in the last hour |
| `txn_count_24h`, `amount_sum_24h` | Portfolio transactions and value in the last day |
| `v1` to `v28` | Published PCA components |

The public data has no card or customer identifier, so window features are
computed over the single euro portfolio rather than per card. This is stated
explicitly; no synthetic identifiers are invented.

## Preparing data

```sh
make data
```

or

```sh
python packs/card_fraud/generator.py --out data/packs/card_fraud
```

The script downloads `creditcard.csv` once, verifies the checksum, writes
`events.jsonl`, `labels.jsonl`, and a manifest. Set `--out` to a directory with
enough free space; the full download and converted events need about 350 MB.

## Limitations

- Anonymized PCA features limit explainability. Reason codes name components,
  not business drivers.
- No card, customer, merchant, or device data is available, so the investigation
  runtime can only read the transaction record.
- The dataset covers two days in 2013. It is a useful benchmark, not a current
  fraud distribution.
