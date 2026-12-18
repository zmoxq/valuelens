import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from valuelens.ledger import CUTOFF, Evidence, connect, history, originals, revise, seed

T = "2025-02-06T21:00:00Z"
E = Evidence("test", "synthetic", "test://fixture", "p1", T, "fixture", "test only")


def change(db, **options):
    params = dict(previous=1, cutoff=T, adjustment_bp=-10, reason="test only",
                  confirmed_by="test reviewer", evidence=[E])
    return revise(db, **(params | options))


class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.v = seed(self.db)

    def test_seed_reopen(self):
        with closing(connect(self.path)) as db:
            self.assertEqual(seed(db), self.v)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 3)

    def test_research_card(self):
        v = self.v
        self.assertEqual((v["estimate_num"], v["estimate_den"]), (25472, 80539))
        self.assertEqual(v["historical_simulation"], 1)
        self.assertEqual(v["category"], "independent")
        self.assertIn("任何负偏差", v["review_rules"])
        self.assertIn("716", v["review_rules"])
        self.assertEqual(len(v["evidence"]), 8)
        items = {e["item"]: e for e in v["evidence"]}
        self.assertIsNone(items["membership"]["available_by_utc"])
        self.assertEqual(items["2024Q1"]["accepted_utc"], "2024-04-26T00:22:11.000000+00:00")
        for q, pair in zip(("2023Q1", "2024Q1", "2023Q4", "2024Q4"),
                           ("17415/69787", "25472/80539", "23697/86310", "30972/96469")):
            self.assertTrue(items[q]["derivation"].startswith(pair))

    def test_cutoff(self):
        self.assertIsNone(history(self.db, as_of="2025-02-05T20:59:59.999999Z"))
        self.assertEqual(history(self.db, as_of=CUTOFF), self.v)
        self.assertIsNone(history(self.db, recorded_by=CUTOFF))
        self.assertRaises(ValueError, history, self.db, as_of="2025-02-05")

    def test_replay(self):
        v2 = change(self.db)
        self.assertEqual(Fraction(v2["estimate_num"], v2["estimate_den"]),
                         Fraction(25472, 80539) - Fraction(1, 1000))
        self.assertEqual(v2["previous_version"], 1)
        self.assertEqual(len(v2["evidence"]), 9)
        self.assertEqual(history(self.db, as_of=CUTOFF), self.v)
        self.assertEqual(history(self.db, recorded_by=self.v["recorded_utc"]), self.v)
        self.assertEqual(history(self.db, as_of="2025-02-06T16:00:00-05:00"), v2)
        self.assertEqual(seed(self.db), self.v)
        self.assertEqual(history(self.db), v2)

    def test_same_cutoff(self):
        v2 = change(self.db)
        v3 = change(self.db, previous=2, evidence=[replace(E, item="third")], adjustment_bp=0)
        self.assertEqual(history(self.db, as_of=T), v3)
        self.assertEqual(history(self.db, version=2), v2)
        self.assertEqual(v3["estimate_num"], 25472)
        self.assertEqual(v3["evidence_count"], 10)
        self.assertRaises(ValueError, change, self.db, previous=3, cutoff=CUTOFF)

    def test_pit_rollback(self):
        for t in ("2025-02-06T16:00:00.000001-05:00", "2026-01-01T00:00Z",
                  "2025-02-05", "", "2015-01-01T00:00Z"):
            with self.subTest(t=t), self.assertRaises(ValueError):
                change(self.db, evidence=[E, replace(E, item="bad", available_by=t)])
        for table in ("research_snapshots", "expectations", "expectation_evidence"):
            self.assertFalse(self.db.execute(f"SELECT * FROM {table} WHERE version>1").fetchall())

    def test_sec(self):
        a = next(originals())
        for e in (replace(a, accepted=None), replace(a, filed_on=None),
                  replace(a, filed_on="2025-02-07"),
                  replace(a, accepted=T, filed_on="2025-02-06", available_by=T)):
            with self.assertRaises(ValueError):
                change(self.db, evidence=[replace(e, item="new")])

    def test_invalid_revisions(self):
        for kw in (dict(previous=2), dict(previous=0), dict(reason=" "), dict(confirmed_by=""),
                   dict(evidence=[]), dict(cutoff="2026-01-01T00:00Z"), dict(adjustment_bp=1.5)):
            with self.assertRaises(ValueError):
                change(self.db, **kw)

    def test_sealed(self):
        for table in ("research_snapshots", "expectations", "expectation_evidence"):
            for sql in (f"UPDATE {table} SET version=1", f"DELETE FROM {table}",
                        f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}"):
                with self.assertRaises(sqlite3.IntegrityError), self.db:
                    self.db.execute(sql)
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("""INSERT INTO expectation_evidence VALUES
                (1,'other','s','u','l',NULL,NULL,'2024',NULL,'x','y')""")
        self.assertEqual(history(self.db), self.v)

    def test_concurrent(self):
        def write(_):
            with closing(connect(self.path)) as db:
                try:
                    return change(db)["version"]
                except ValueError as exc:
                    self.assertIn("stale", str(exc))
                    return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(write, range(2))), [0, 2])
