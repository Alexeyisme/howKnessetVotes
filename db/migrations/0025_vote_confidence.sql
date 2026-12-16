-- The vote that installs a government (Basic Law: The Government §13(d)) had no type of its own: the source asks
-- "to accept the government's (or the Prime Minister's) statement", the same question as for many other statements,
-- so it was 'other' and missing from every list of main votes (found 2026-12-16, the 38th government's vote 46858).
-- hkv.ingest.kinds derives it after every load from the title and that question: derived_motion takes precedence
-- over the option's motion type.
--
-- The source can also give a vote another vote's title: on 29 Dec 2022 the confidence vote in the 37th government
-- (37889) is titled as the Speaker's election and the Speaker's election (37888) as the government's debate, while
-- each vote's agenda item says otherwise. Such titles are corrected by hand (hkv/ingest/vote_titles.toml, with
-- evidence); title_he is the title the site shows and source_title_he the source's, and title_basis says why they
-- differ (NULL: as published).

DROP TRIGGER vote_revision ON vote;

ALTER TABLE vote
    ADD COLUMN derived_motion  text CHECK (derived_motion IN ('confidence')),
    ADD COLUMN source_title_he text,
    ADD COLUMN title_basis     text CHECK (title_basis IN ('curated'));

UPDATE vote SET source_title_he = title_he;

CREATE TRIGGER vote_revision BEFORE UPDATE ON vote FOR EACH ROW
    EXECUTE FUNCTION capture_revision('present_in', 'motion_type', 'stage', 'legacy_item_he',
                                      'occurred_at', 'occurred_on', 'occurred_basis',
                                      'derived_motion', 'title_he', 'title_basis');
