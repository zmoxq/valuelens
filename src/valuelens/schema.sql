CREATE TABLE IF NOT EXISTS research_snapshots (
    version INTEGER PRIMARY KEY CHECK(version >= 1),
    cik TEXT NOT NULL CHECK(cik='0001652044'),
    cutoff_utc TEXT NOT NULL CHECK(cutoff_utc >= '2016-01-01' AND cutoff_utc < '2026-01-01'),
    recorded_utc TEXT NOT NULL CHECK(recorded_utc > cutoff_utc),
    research_card TEXT NOT NULL,
    historical_simulation INTEGER NOT NULL CHECK(historical_simulation=1),
    FOREIGN KEY(version) REFERENCES expectations(version) DEFERRABLE INITIALLY DEFERRED
) STRICT;

CREATE TABLE IF NOT EXISTS expectations (
    version INTEGER PRIMARY KEY REFERENCES research_snapshots(version),
    previous_version INTEGER REFERENCES expectations(version),
    metric TEXT NOT NULL CHECK(metric='consolidated US GAAP operating margin'),
    target_start TEXT NOT NULL CHECK(target_start='2025-01-01'),
    target_end TEXT NOT NULL CHECK(target_end='2025-03-31'),
    category TEXT NOT NULL CHECK(category='independent'),
    baseline_income INTEGER NOT NULL CHECK(baseline_income=25472),
    baseline_revenue INTEGER NOT NULL CHECK(baseline_revenue=80539),
    adjustment_bp INTEGER NOT NULL,
    estimate_num INTEGER NOT NULL,
    estimate_den INTEGER NOT NULL CHECK(estimate_den>0),
    review_rules TEXT NOT NULL CHECK(length(trim(review_rules))>0),
    reason TEXT NOT NULL CHECK(length(trim(reason))>0),
    confirmed_by TEXT NOT NULL CHECK(length(trim(confirmed_by))>0),
    evidence_count INTEGER NOT NULL CHECK(evidence_count>0),
    CHECK((version=1 AND previous_version IS NULL AND adjustment_bp=0)
          OR (version>1 AND previous_version IS version-1))
) STRICT;

CREATE TABLE IF NOT EXISTS expectation_evidence (
    version INTEGER NOT NULL REFERENCES expectations(version) DEFERRABLE INITIALLY DEFERRED,
    item TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    location TEXT NOT NULL,
    accepted_utc TEXT,
    filed_on TEXT,
    available_by_utc TEXT,
    membership_as_of TEXT,
    raw_value TEXT NOT NULL,
    derivation TEXT NOT NULL,
    CHECK((item='membership' AND membership_as_of IS '2024-12-23' AND available_by_utc IS NULL)
       OR (item!='membership' AND membership_as_of IS NULL AND available_by_utc IS NOT NULL)),
    PRIMARY KEY(version,item)
) STRICT;

CREATE TRIGGER IF NOT EXISTS sealed BEFORE INSERT ON expectation_evidence
WHEN EXISTS(SELECT 1 FROM expectations WHERE version=NEW.version)
BEGIN SELECT RAISE(ABORT,'sealed evidence'); END;

CREATE TRIGGER IF NOT EXISTS check_snapshot BEFORE INSERT ON research_snapshots
WHEN NEW.version != (SELECT coalesce(max(version),0)+1 FROM research_snapshots)
 OR EXISTS(SELECT 1 FROM research_snapshots
           WHERE cutoff_utc>NEW.cutoff_utc OR recorded_utc>=NEW.recorded_utc)
BEGIN SELECT RAISE(ABORT,'out of sequence'); END;

CREATE TRIGGER IF NOT EXISTS check_version BEFORE INSERT ON expectations
WHEN EXISTS(SELECT 1 FROM expectations WHERE version=NEW.version)
 OR NEW.evidence_count != (SELECT count(*) FROM expectation_evidence WHERE version=NEW.version)
 OR EXISTS(SELECT 1 FROM expectation_evidence e JOIN research_snapshots s USING(version)
           WHERE e.version=NEW.version AND e.available_by_utc>s.cutoff_utc)
BEGIN SELECT RAISE(ABORT,'invalid evidence or duplicate version'); END;
