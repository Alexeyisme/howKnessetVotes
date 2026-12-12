-- Search finds votes by their own title (agenda motions, no-confidence votes, announcements: a quarter of all votes
-- have no bill). Hebrew queries match words of the normalised title, like bill_title_trgm does for bills; queries in
-- other languages go through text_translation and vote_title_sha_idx.
CREATE INDEX vote_title_trgm ON vote USING gin (he_norm(title_he) gin_trgm_ops);
