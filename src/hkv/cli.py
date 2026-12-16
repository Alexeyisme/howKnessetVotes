"""hkv ingest --from 2025-01-01 --to 2025-06-30   |   hkv verify --from ... --to ... --sample 30"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

import psycopg

from hkv.ingest.loader import Loader
from hkv.ingest.verify import coverage, sample_against_source
from hkv.sources.odata import ODataClient

DEFAULT_DB = "postgresql://knesset:knesset@localhost:5433/knesset"
RAW_DIR = Path(os.environ.get("HKV_RAW_DIR", Path(__file__).resolve().parents[2] / "data" / "raw"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hkv")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ingest", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--from", dest="date_from", type=dt.date.fromisoformat, required=True)
        p.add_argument("--to", dest="date_to", type=dt.date.fromisoformat, required=True)
        p.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    sub.choices["ingest"].add_argument("--skip-reference", action="store_true", help="do not reload terms/people/factions/positions")
    accept_help = "apply a reference load the history check stopped, after checking the source (Loader._check_history)"
    sub.choices["ingest"].add_argument("--accept-source-changes", action="store_true", help=accept_help)
    sub.choices["verify"].add_argument("--sample", type=int, default=20)
    bf = sub.add_parser("backfill", help="parallel historical load of votes (reference data must be loaded)")
    bf.add_argument("--from", dest="date_from", type=dt.date.fromisoformat, required=True)
    bf.add_argument("--to", dest="date_to", type=dt.date.fromisoformat, required=True)
    bf.add_argument("--workers", type=int, default=3)
    bf.add_argument("--months", type=int, default=3, help="period size per work item")
    bf.add_argument("--skip", action="append", default=[], help="FROM..TO already loaded, e.g. 2025-01-01..2025-06-30")
    bf.add_argument("--log", type=Path, default=Path("logs/backfill.log"))
    bf.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    lg = sub.add_parser("legacy", help="official totals, v4-missing votes and reason flags from legacy Votes.svc (<= 2021-07)")
    lg.add_argument("--from", dest="date_from", type=dt.date.fromisoformat, required=True)
    lg.add_argument("--to", dest="date_to", type=dt.date.fromisoformat, required=True)
    lg.add_argument("--log", type=Path, default=Path("logs/legacy.log"))
    lg.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    up = sub.add_parser("update", help="daily incremental update: reference data + trailing window of votes")
    up.add_argument("--days", type=int, default=30, help="re-read votes of the last N days (catches corrections)")
    up.add_argument("--skip-reference", action="store_true")
    up.add_argument("--accept-source-changes", action="store_true", help=accept_help)
    up.add_argument("--quick", action="store_true",
                    help="no reference data, and stop right after the votes if nothing new was found (10-minute runs)")
    up.add_argument("--log", type=Path, default=Path("logs/update.log"), help="log file, or - for stderr")
    up.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    ini = sub.add_parser("initiators", help="load KNS_BillInitiator for all bills in the database")
    ini.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    tp = sub.add_parser("topics", help="sync topic taxonomy, rule-based bill topics and Russian faction names")
    tp.add_argument("--official", action="store_true", help="first refresh the official law classification from OData (~5 min)")
    tp.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    nm = sub.add_parser("names", help="member and faction names in en/ru (Knesset website, Wikidata, curated lists)")
    nm.add_argument("--refresh", action="store_true", help="re-fetch members who already have official names")
    nm.add_argument("--no-official-factions", action="store_true", help="skip current-Knesset faction names from the website")
    nm.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    co = sub.add_parser("coalition", help="government posts from OData, then governments and coalition/opposition per faction")
    co.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    tr = sub.add_parser("translate", help="machine translations of bill and vote titles and bill summaries (Claude API; ANTHROPIC_API_KEY)")
    tr.add_argument("--lang", default=os.environ.get("HKV_TRANSLATE_LANGS", "en,ru,ar"), help="comma-separated: en, ru, ar (default as hkv update)")
    tr.add_argument("--limit", type=int, help="translate at most N pending titles per language (newest first)")
    tr.add_argument("--stub", action="store_true", help="mark instead of translating (dry run without an API key)")
    tr.add_argument("--retry-failed", action="store_true", help="also retry titles whose translation failed the checks before")
    tr.add_argument("--since", help="only titles last voted on or after this date (YYYY-MM-DD)")
    tr.add_argument("--recheck", action="store_true", help="no API calls: store earlier rejected translations that pass the current checks")
    tr.add_argument("--redo-terms", action="store_true", help="no API calls: delete machine translations that lack an enforced glossary term; the next run translates them again")
    tr.add_argument("--batch", action="store_true", help="send the backlog as one Message Batch (half price, waits for the results, often up to an hour)")
    tr.add_argument("--kind", default="title,summary,notes,positions",
                    help="comma-separated: title (bill and vote titles), summary (official bill summaries), notes (descriptions from explanatory notes), "
                         "positions (debate and reservation summaries)")
    tr.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    nt = sub.add_parser("notes", help="bill descriptions from the sponsors' explanatory notes where SummaryLaw is missing (Claude API)")
    nt.add_argument("--documents", action="store_true", help="first reload the document lists (KNS_DocumentBill) of all voted bills (~5 min)")
    nt.add_argument("--limit", type=int, help="describe at most N bills (most recently voted first)")
    nt.add_argument("--stub", action="store_true", help="placeholder text instead of the model (dry run without an API key)")
    nt.add_argument("--retry-failed", action="store_true", help="also retry bills that failed before")
    nt.add_argument("--batch", action="store_true", help="send the backlog as one Message Batch (half price, waits for the results)")
    nt.add_argument("--contested", action="store_true", help="only bills whose final vote split the coalition and the opposition")
    nt.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    for name, what in (("debate", "the plenum debate on bills that reached a final vote: speakers, summary and arguments (Claude API)"),
                       ("reservations", "the reservations filed for the second reading: who proposed how many on which sections (Claude API)")):
        x = sub.add_parser(name, help=what)
        x.add_argument("--limit", type=int, help="at most N bills (most recent final vote first)")
        x.add_argument("--all", action="store_true", help="every final vote, not only contested ones (coalition and opposition majorities differed)")
        x.add_argument("--stub", action="store_true", help="placeholder output instead of the model (dry run without an API key)")
        x.add_argument("--retry-failed", action="store_true", help="also retry bills that failed before")
        x.add_argument("--batch", action="store_true", help="send the backlog as one Message Batch (half price, waits for the results)")
        x.add_argument("--recheck", action="store_true", help="no requests: store earlier failed outputs that pass the current checks (reservations)")
        x.add_argument("--redo", action="store_true", help="summarise again the stored debates that were cut or have no argument for one side (debate)")
        x.add_argument("--bill", type=int, action="append", help="only this Knesset bill id (repeatable); with --redo, its debate is redone whatever it is (debate)")
        x.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    nw = sub.add_parser("newterm", help="newest Knesset: what the source has published, what is left by hand, entries to paste (read-only)")
    nw.add_argument("--state", action="store_true", help="one line that changes only when the new Knesset reaches a new stage")
    nw.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    da = sub.add_parser("dates", help="every vote: the day it was held where the source dates it by its sitting (hkv.ingest.dates)")
    da.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    ki = sub.add_parser("kinds", help="every vote: the vote that installs a government, and titles corrected by hand (hkv.ingest.kinds)")
    ki.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    st = sub.add_parser("status", help="load coverage per year and backfill worker liveness")
    st.add_argument("--log", type=Path, default=Path("logs/backfill.log"))
    st.add_argument("--db", default=os.environ.get("DATABASE_URL", DEFAULT_DB))
    args = ap.parse_args(argv)

    if args.cmd == "status":
        return status(args.db, args.log)
    if args.cmd == "newterm":
        from hkv.newterm import render, report, state
        with psycopg.connect(args.db) as conn:
            r = report(conn)
        print(state(r) if args.state else render(r))
        return 0
    if args.cmd == "translate":
        import logging

        from hkv.translate import ClaudeTranslator, StubTranslator, sync as sync_translations
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s")
        if args.recheck:
            from hkv.translate import recheck_failed
            with psycopg.connect(args.db) as conn:
                print(recheck_failed(conn))
            return 0
        if args.redo_terms:
            from hkv.translate import drop_missing_terms
            with psycopg.connect(args.db) as conn:
                print(drop_missing_terms(conn))
            return 0
        translator = StubTranslator() if args.stub else ClaudeTranslator()
        with psycopg.connect(args.db) as conn:
            print(sync_translations(conn, translator, [x.strip() for x in args.lang.split(",") if x.strip()], limit=args.limit, retry_failed=args.retry_failed, since=args.since,
                                    kinds=[x.strip() for x in args.kind.split(",") if x.strip()], batch=args.batch))
        return 0
    if args.cmd == "notes":
        import logging

        from hkv.notes import ClaudeSummarizer, StubSummarizer, sync as sync_notes
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s")
        with psycopg.connect(args.db) as conn:
            if args.documents:
                loader = Loader(conn, ODataClient(raw_dir=RAW_DIR))
                loader.load_documents([r[0] for r in conn.execute(
                    "SELECT DISTINCT b.knesset_bill_id FROM bill b JOIN vote_subject vs ON vs.bill_id = b.id")])
                print(dict(loader.counts))
            print(sync_notes(conn, StubSummarizer() if args.stub else ClaudeSummarizer(), RAW_DIR / "knesset_files",
                             limit=args.limit, retry_failed=args.retry_failed, batch=args.batch, contested_only=args.contested))
        return 0
    if args.cmd in ("debate", "reservations"):
        import logging
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s")
        opts = dict(limit=args.limit, retry_failed=args.retry_failed, batch=args.batch, contested_only=not args.all)
        with psycopg.connect(args.db) as conn:
            if args.cmd == "debate":
                from hkv.debate import ClaudeSummarizer, StubSummarizer, sync as sync_debates
                print(sync_debates(conn, StubSummarizer() if args.stub else ClaudeSummarizer(), RAW_DIR / "knesset_files",
                                   loader=Loader(conn, ODataClient(raw_dir=RAW_DIR)), redo=args.redo, bills=args.bill, **opts))
            elif args.recheck:
                from hkv.reservations import recheck
                print(recheck(conn, RAW_DIR / "knesset_files"))
            else:
                from hkv.reservations import ClaudeExtractor, StubExtractor, sync as sync_reservations
                print(sync_reservations(conn, StubExtractor() if args.stub else ClaudeExtractor(), RAW_DIR / "knesset_files", **opts))
        return 0
    if args.cmd == "initiators":
        import logging
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
        with psycopg.connect(args.db) as conn:
            loader = Loader(conn, ODataClient(raw_dir=RAW_DIR))
            loader.load_initiators([r[0] for r in conn.execute("SELECT knesset_bill_id FROM bill")])
            print(dict(loader.counts))
        return 0
    if args.cmd == "names":
        import logging

        from hkv.names import LiveSources, cache_photos, sync_factions, sync_members, sync_parties, sync_photos
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s")
        src = LiveSources(RAW_DIR)
        with psycopg.connect(args.db, autocommit=True) as conn:
            print(sync_members(conn, src, refresh=args.refresh))
            print(sync_photos(conn, src))
            print(cache_photos(conn))
            print(sync_factions(conn, None if args.no_official_factions else src))
            print(sync_parties(conn))
        return 0
    if args.cmd == "dates":
        from hkv.ingest import dates
        with psycopg.connect(args.db) as conn:
            loader = Loader(conn, ODataClient(raw_dir=RAW_DIR))  # no source request: derived from stored votes and ballots
            moved = dates.derive(conn, loader.issue)
            if moved:
                loader.resolve_affiliations(moved)
            n = conn.execute("SELECT occurred_basis, count(*) FROM vote WHERE occurred_basis IS NOT NULL GROUP BY 1").fetchall()
        print(f"shown dates: {dict(n)}; moved to another day: {moved}; run `hkv coalition` for the coalition per vote")
        return 0
    if args.cmd == "kinds":
        from hkv.ingest import kinds
        with psycopg.connect(args.db) as conn:
            loader = Loader(conn, ODataClient(raw_dir=RAW_DIR))  # no source request: derived from stored votes
            changed = kinds.derive(conn, loader.issue)
            n = conn.execute("SELECT derived_motion, count(*) FROM vote WHERE derived_motion IS NOT NULL GROUP BY 1").fetchall()
        print(f"changed: {changed}; derived motions: {dict(n)}")
        return 0
    if args.cmd == "coalition":
        import logging

        from hkv.coalition import derive, load_positions
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s")
        with psycopg.connect(args.db, autocommit=True) as conn:
            print(load_positions(conn, ODataClient(raw_dir=RAW_DIR)))
            print(derive(conn))
        return 0
    if args.cmd == "topics":
        from hkv.topics import sync
        with psycopg.connect(args.db, autocommit=True) as conn:
            if args.official:
                from hkv.topics.official import load as load_official
                print(load_official(conn, ODataClient(raw_dir=RAW_DIR)))
            print(sync(conn))
        return 0
    if args.cmd == "update":
        import logging

        from hkv.ingest.update import update
        fmt = "%(asctime)s %(levelname)-7s %(name)s %(message)s"
        if str(args.log) == "-":  # stderr, e.g. into journald on the server
            logging.basicConfig(level=logging.INFO, format=fmt)
        else:
            args.log.parent.mkdir(parents=True, exist_ok=True)
            logging.basicConfig(filename=args.log, level=logging.INFO, format=fmt)
        from hkv.sources.odata import SourceBlocked
        with psycopg.connect(args.db) as conn:
            try:
                print(update(conn, ODataClient(raw_dir=RAW_DIR), days=args.days, reference=not args.skip_reference, quick=args.quick,
                             accept_source_changes=args.accept_source_changes))
            except SourceBlocked as e:
                if not args.quick:
                    raise  # the full update fails, so the alert says the source is blocking us
                logging.getLogger("hkv.update").warning("quick: source blocks us, skipped: %s", e)  # no failure every 10 min
        return 0
    if args.cmd == "legacy":
        import logging

        from hkv.ingest.legacy import LegacyLoader
        from hkv.sources.odata import LEGACY_URL
        args.log.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=args.log, level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
        legacy = ODataClient(LEGACY_URL, source="knesset_votes_legacy", raw_dir=RAW_DIR)
        with psycopg.connect(args.db) as conn:
            result = LegacyLoader(conn, legacy, ODataClient(raw_dir=RAW_DIR)).load(args.date_from, args.date_to)
        print(result)
        return 0

    if args.cmd == "backfill":
        from hkv.ingest.backfill import backfill
        skip = [tuple(dt.date.fromisoformat(x) for x in s.split("..")) for s in args.skip]
        return backfill(args.db, RAW_DIR, args.date_from, args.date_to, workers=args.workers, months=args.months,
                        log_file=args.log, skip=skip)

    v4 = ODataClient(raw_dir=RAW_DIR)
    with psycopg.connect(args.db) as conn:
        if args.cmd == "ingest":
            loader = Loader(conn, v4, accept_source_changes=args.accept_source_changes)
            if not args.skip_reference:
                loader.load_reference()
                print("reference loaded", flush=True)
            ids = loader.load_votes(args.date_from, args.date_to)
            print(f"votes loaded: {len(ids)}", flush=True)
            loader.resolve_affiliations(ids)
            print(f"affiliations: {dict(loader.counts)}", flush=True)
        else:
            for key, rows in coverage(conn, args.date_from, args.date_to).items():
                print(f"{key}: {rows}")
            diffs = sample_against_source(conn, v4, args.date_from, args.date_to, args.sample)
            bad = [d for d in diffs if d["missing_in_db"] or d["extra_in_db"]]
            print(f"sample vs source: {len(diffs)} votes, {len(bad)} differ")
            for d in bad:
                print(f"  {d}")
            return 1 if bad else 0
    return 0


def status(db_url: str, log_file: Path) -> int:
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            """SELECT extract(year FROM v.occurred_on)::int, count(*), count(*) FILTER (WHERE c.n > 0), coalesce(sum(c.n), 0)::bigint
               FROM vote v CROSS JOIN LATERAL (SELECT count(*) AS n FROM ballot b WHERE b.vote_id = v.id) c
               GROUP BY 1 ORDER BY 1""").fetchall()
        print("year  votes  with_ballots  ballots")
        for y, n, w, b in rows:
            print(f"{y}  {n:5}  {w:12}  {b:7}")
        issues = conn.execute("SELECT issue_type, count(*) FROM data_issue WHERE status = 'open' GROUP BY 1 ORDER BY 2 DESC").fetchall()
        print("open issues:", dict(issues))
        from hkv.names import load_bill_statuses
        known = load_bill_statuses()
        new = [label for (label,) in conn.execute(
            """SELECT DISTINCT btrim(s.label_he) FROM bill b JOIN bill_status s ON s.knesset_status_id = b.status_id
               WHERE EXISTS (SELECT 1 FROM vote_subject vs WHERE vs.bill_id = b.id) ORDER BY 1""") if label not in known]
        if new:   # shown in Hebrew on the en/ru/ar sites until names/curated/bill_status.toml has them
            print("bill statuses without a translation:", new)
    if log_file.exists():
        now = dt.datetime.now()
        last: dict[str, dt.datetime] = {}
        for line in log_file.read_text(encoding="utf-8").splitlines()[-2000:]:
            parts = line.split()
            if len(parts) > 4 and parts[2] == "MainProcess" and parts[4] == "backfill":
                last.clear()  # a new backfill run started: older workers are gone
            if len(parts) > 2 and parts[2].startswith("SpawnPoolWorker"):
                try:
                    last[parts[2]] = dt.datetime.strptime(f"{parts[0]} {parts[1][:8]}", "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass
        for worker, ts in sorted(last.items()):
            age = (now - ts).total_seconds()
            print(f"{worker}: last log {age:.0f}s ago{'  <-- STALLED?' if age > 300 else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
