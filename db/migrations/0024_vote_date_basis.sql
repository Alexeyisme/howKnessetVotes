-- The Knesset sometimes dates a vote by its sitting instead of the moment it was held (found 2026-12-12): an
-- electronic vote stamped with the sitting's opening time while its ballots carry the real time, and a roll-call final
-- reading dated on the sitting's first day while its own second reading was held a day or two later.
-- occurred_at/occurred_on are what the site shows and sorts by; the source's values are kept beside them and
-- occurred_basis says why the two differ (NULL: as published). hkv.ingest.dates derives them after every load, so a
-- change of the shown date is not a revision; a change of the source's date still is.

DROP TRIGGER vote_revision ON vote;

ALTER TABLE vote
    ADD COLUMN source_occurred_at timestamptz,
    ADD COLUMN source_occurred_on date,
    ADD COLUMN occurred_basis     text CHECK (occurred_basis IN ('ballot_times', 'sitting_order'));

UPDATE vote SET source_occurred_at = occurred_at, source_occurred_on = occurred_on;

CREATE TRIGGER vote_revision BEFORE UPDATE ON vote FOR EACH ROW
    EXECUTE FUNCTION capture_revision('present_in', 'motion_type', 'stage', 'legacy_item_he',
                                      'occurred_at', 'occurred_on', 'occurred_basis');
