# ValueLens · M3.2 Round 1

Single-series historical simulation for Alphabet, CIK 0001652044. Python 3.11+,
SQLite 3.37+ and IANA timezone data. Run offline from the repository root.

```sh
PYTHONPATH=src python3 -m valuelens
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The first command creates valuelens.sqlite3 and imports V1 once. Supply a path
as the first argument for a different database. Generated databases stay local.
The accepted M3.1 card is bundled byte-for-byte and embedded in the snapshot.
Its date is the review date. recorded_utc is the actual database insertion time.

```python
from contextlib import closing
from valuelens.ledger import connect, history, seed

with closing(connect("valuelens.sqlite3")) as db:
    original = seed(db)
    assert history(db, as_of="2025-02-05T21:00Z", version=1) == original
    assert history(db, recorded_by="2025-02-05T21:00Z") is None
```

All filters are inclusive and intersect. Omit version for the latest matching
revision. A research replay alone includes later-recorded simulations. Supply
recorded_by to reproduce what was actually recorded by a given instant.

Use ledger.revise through the Python API with an explicit predecessor, reason,
reviewer's attestation, new uniquely named Evidence items and an absolute signed
integer adjustment in basis points versus 25472/80539. Each version retains
earlier evidence. The reason should identify superseded inputs. The reviewer
verifies provenance, availability and interpretation. No automated source
verification or identity authentication is performed. Direct SQL writes are
unsupported. Only the three named tables are used, with one snapshot per version.

Round 1 accepts revision cutoffs from the original close through Q1 2025 ET.
This is a local guard for the single example. Inputs need timezone offsets.
SEC acceptance must precede the research day in New York. Date-only filings
use end of filing day as a conservative availability bound. The public call
uses end of event day Pacific time, with no claim about transcript publication.
Index eligibility uses the reconstructed membership date separately.
Only 2024 Q1 income and revenue enter the V1 ratio. No target results are loaded.
