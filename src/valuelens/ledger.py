"""One historical simulation, with separate research and recording clocks."""
import sqlite3
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
CUTOFF = "2025-02-05T16:00:00-05:00"
BASE = Fraction(25472, 80539)
CARD = Path(__file__).with_name("ValueLens-M3.1-001.md").read_bytes()
if sha256(CARD).hexdigest() != "2a7c9328d08fc985c64c8c26f182c2da7bd6553b33aeb5627b68ddc85957a42b":
    raise ValueError("V1 research card changed")
NOTE = CARD.decode()
RULES = NOTE.split("## 预先登记的复核规则")[1].split("## 最终复核")[0].strip() + "\n" + next(
    line for line in NOTE.splitlines() if line.startswith("- 补充基准风险")
)


def utc(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("explicit timezone required")
    return dt.astimezone(UTC).isoformat(timespec="microseconds")


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA recursive_triggers=ON")
    db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf8"))
    for table in ("research_snapshots", "expectations", "expectation_evidence"):
        for op in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS block_{table}_{op}
                BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'append only'); END""")
    return db


@dataclass(frozen=True)
class Evidence:
    item: str
    source: str
    url: str
    location: str
    available_by: str
    raw_value: str
    derivation: str
    accepted: str | None = None
    filed_on: str | None = None

    def row(self, cutoff):
        if not all(x and x.strip() for x in astuple(self)[:7]):
            raise ValueError("incomplete evidence")
        available = utc(self.available_by)
        if not "2016" <= available <= cutoff:
            raise ValueError("outside point-in-time window")
        accepted = None
        if self.accepted or self.filed_on or "sec.gov/" in self.url.lower():
            if not self.accepted or not self.filed_on:
                raise ValueError("missing SEC dates")
            accepted = utc(self.accepted)
            received = datetime.fromisoformat(accepted).astimezone(NY).date()
            filed = date.fromisoformat(self.filed_on)
            day = datetime.fromisoformat(cutoff).astimezone(NY).date()
            known = datetime.fromisoformat(available).astimezone(NY).date()
            if not (date(2016, 1, 1) <= received <= filed <= known
                    and received < day and accepted <= available):
                raise ValueError("invalid SEC chronology")
        return (self.item, self.source, self.url, self.location, accepted, self.filed_on,
                available, None, self.raw_value, self.derivation)


def originals():
    # Conservative bounds for date-only disclosures, not publication timestamps.
    def sec(key, location, raw, use, annual=False):
        if annual:
            accession, doc = "0001652044-25-000010", "googexhibit991q42024.htm"
            received, filed = "2025-02-04T16:01:27-05:00", "2025-02-04"
        else:
            accession, doc = "0001652044-24-000053", "goog-20240331.htm"
            received, filed = "2024-04-25T20:22:11-04:00", "2024-04-26"
        url = f"https://www.sec.gov/Archives/edgar/data/1652044/{accession.replace('-', '')}/{doc}"
        bound = datetime.combine(date.fromisoformat(filed), datetime.max.time(), NY)
        return Evidence(key, accession, url, location, bound.isoformat(), raw, use, received, filed)

    for quarter, income, sales in (("2023Q1", 17415, 69787), ("2024Q1", 25472, 80539),
                                   ("2023Q4", 23697, 86310), ("2024Q4", 30972, 96469)):
        q4 = quarter.endswith("Q4")
        yield sec(quarter, ("EX-99.1" if q4 else "Part I Item 1") +
                  " Consolidated Statements of Income / " + quarter,
                  f"USD millions: Income from operations={income}, Revenues={sales}",
                  f"{income}/{sales} " + ("baseline" if quarter == "2024Q1" else "context"), q4)
    yield sec("severance", "Part I Item 2 / compensation",
              "2024Q1 USD millions: 153+247+217+99=716", "716/80539, no add-back")
    yield sec("cloud", "EX-99.1 Segment Operating Results",
              "2023Q4/2024Q4 USD millions: 864/2093", "context only", True)
    yield Evidence("call", "Alphabet 2024 Q4 public call",
                   "https://abc.xyz/investor/events/event-details/2025/2024-Q4-Earnings-Call/",
                   "CFO segment review and outlook, 13:30 PT start",
                   "2025-02-04T23:59:59.999999-08:00", NOTE.split("## 为什么不调整")[1].split("## 预先")[0],
                   "qualitative only, transcript publication unknown")


def history(db, *, as_of=None, recorded_by=None, version=None):
    """Latest eligible full version, or None. Evidence is immutable after insertion."""
    row = db.execute("""SELECT * FROM expectations JOIN research_snapshots USING(version)
        WHERE cutoff_utc<=? AND recorded_utc<=? AND (? IS NULL OR version=?)
        ORDER BY version DESC LIMIT 1""",
        (utc(as_of) if as_of is not None else "9999",
         utc(recorded_by) if recorded_by is not None else "9999", version, version)).fetchone()
    if row is None:
        return None
    evidence = db.execute("SELECT * FROM expectation_evidence WHERE version=? ORDER BY item",
                          (row["version"],))
    return dict(row, evidence=[dict(e) for e in evidence])


def seed(db):
    return _append(db, 0, CUTOFF, 0, "M3.1-001 V1 同季持平", "M3.1-001 Accepted", ())


def revise(db, *, previous, cutoff, adjustment_bp, reason, confirmed_by, evidence):
    """Human approval attestation. Adjustment is absolute vs V1, in basis points."""
    if type(previous) is not int or previous < 1 or not reason.strip() or not confirmed_by.strip():
        raise ValueError("previous version, reason and human confirmation required")
    additions = tuple(evidence)
    if not additions:
        raise ValueError("revision evidence required")
    return _append(db, previous, cutoff, adjustment_bp, reason, confirmed_by, additions)


def _append(db, previous, cutoff, bp, reason, actor, additions):
    cutoff = utc(cutoff)
    if type(bp) is not int or not utc(CUTOFF) <= cutoff < utc("2025-04-01T00:00:00-04:00"):
        raise ValueError("invalid adjustment or cutoff outside first-round scope")
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = history(db)
        if last and not previous:
            return history(db, version=1)
        if previous != (last["version"] if last else 0):
            raise ValueError("stale predecessor")
        if last and cutoff < last["cutoff_utc"]:
            raise ValueError("backdated revision")
        n = previous + 1
        now = datetime.now(UTC).isoformat(timespec="microseconds")
        db.execute("INSERT INTO research_snapshots VALUES (?,?,?,?,?,1)",
                   (n, "0001652044", cutoff, now, NOTE))
        if previous:
            db.execute("""INSERT INTO expectation_evidence
                SELECT ?,item,source,url,location,accepted_utc,filed_on,available_by_utc,membership_as_of,
                       raw_value,derivation FROM expectation_evidence WHERE version=?""", (n, previous))
        else:
            db.execute("""INSERT INTO expectation_evidence VALUES
                (?, 'membership','Range-Lab-08.zip','lab08/members.csv','SP, NDX',
                 NULL,NULL,NULL,'2024-12-23','GOOG, GOOGL','reconstructed snapshot, one issuer')""", (n,))
            additions = originals()
        for e in additions:
            db.execute("INSERT INTO expectation_evidence VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (n, *e.row(cutoff)))
        count = db.execute("SELECT count(*) FROM expectation_evidence WHERE version=?", (n,)).fetchone()[0]
        estimate = BASE + Fraction(bp, 10000)
        db.execute("""INSERT INTO expectations VALUES (?,?, 'consolidated US GAAP operating margin',
                '2025-01-01','2025-03-31','independent',25472,80539,?,?,?,?,?,?,?)""",
                   (n, previous or None, bp, estimate.numerator, estimate.denominator,
                    RULES, reason, actor, count))
        return history(db, version=n)
