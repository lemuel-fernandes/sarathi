# Pack format

A domain pack is a directory under `packs/` with a `pack.yaml` manifest. The core
loads packs through `core.pack_loader.PackLoader`; no core code changes are needed
to add one.

## Manifest

```yaml
api_version: "1"
name: payments
version: "0.1.0"
description: "UPI-style retail payments with synthetic fraud labels."
domain: payments
currency: INR
event_types:
  - name: payment
    schema: schemas/payment_event.schema.json
    schema_version: "1.0.0"
entity_types:
  - name: merchant
    schema: schemas/merchant.schema.json
    schema_version: "1.0.0"
seed:
  generator: generator.py
  default_rows: 5000
```

| Field | Required | Rules |
| --- | --- | --- |
| `api_version` | yes | Must be `"1"` |
| `name` | yes | Lowercase letters, digits, and underscores; starts with a letter |
| `version` | yes | `MAJOR.MINOR.PATCH` |
| `description` | yes | 10 to 200 characters |
| `domain` | yes | Same format as `name` |
| `currency` | no | Three uppercase letters |
| `event_types` | yes | At least one entry with a unique `name`, a relative `schema` path, and a `schema_version` |
| `entity_types` | no | Same entry shape as `event_types` |
| `schema_version` | yes | `MAJOR.MINOR.PATCH`; a major change uses a new topic |
| `seed.generator` | no | Generator path, default `generator.py` |
| `seed.default_rows` | no | Default row count between 1 and 1,000,000 |

Unknown fields are rejected.

## Directory conventions

```
<pack>/
  pack.yaml
  schemas/
  features/
  models/
  policies/
  tools/
  agents/
  evals/
  generator.py
  README.md
```

`schemas/` and `features/` are required. `features/` must contain at least one
`.yaml` or `.yml` file. The remaining directories are used by later services and
are optional, but packs should include them when they have content.

## Validation

`PackLoader` checks the following before registering a pack:

- `pack.yaml` exists, parses as YAML, and matches the manifest model.
- Every declared schema file exists inside the pack directory and is a valid
  JSON Schema draft 2020-12 document.
- Schema names are unique.
- The generator path exists and does not escape the pack directory.
- `features/` contains at least one YAML file.

`load_all()` validates every discovered pack, rejects duplicate names, and raises
`PackError` with all issues. `validate(path)` returns the issues for one pack.

## Generator contract

A generator is a standalone Python program invoked by
`python -m core.pack_loader.seed <pack>`. It receives:

| Argument | Meaning |
| --- | --- |
| `--out` | Output directory |
| `--rows` | Number of records to generate |
| `--seed` | Integer seed |

The generator owns its output layout. It must be deterministic for a given seed
and row count, must not use network access, and must not use real personal or
financial data. Each pack documents its outputs in its own README.

## Adding a pack

1. Create the directory and `pack.yaml`.
2. Add JSON Schemas under `schemas/`.
3. Add at least one feature file under `features/`.
4. Add a deterministic generator and document it.
5. Run `python -m core.pack_loader.seed <pack>`.
6. Validate with `python -c "from core.pack_loader import PackLoader; print(PackLoader().validate('packs/<pack>'))"`.
