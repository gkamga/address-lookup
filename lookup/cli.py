"""Command-line interface.

    python -m lookup run      --input names.csv [--county KEY | --url URL]
    python -m lookup serve    [--host 0.0.0.0] [--port 8000]
    python -m lookup probe    [--county KEY | --url URL] [--name X] [--save]
    python -m lookup counties
    python -m lookup dry-run  --input names.csv [--county KEY | --url URL]
    python -m lookup selftest
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from .config import Config, load_config


def _add_input_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--input", required=True,
                   help="names file: .csv / .txt / .xlsx (one name per row)")
    p.add_argument("--limit", type=int, default=None,
                   help="process only the first N names (debug)")


def _add_county_args(p: argparse.ArgumentParser) -> None:
    group = p.add_mutually_exclusive_group()
    group.add_argument("--county", default=None, metavar="KEY",
                       help="registry key of the county (see `counties`)")
    group.add_argument("--url", default=None, metavar="URL",
                       help="ad-hoc qPublic search URL for any county")


def _resolve_county(args: argparse.Namespace, cfg: Config) -> None:
    """Apply --county/--url onto cfg (mutates in place; registry or ad-hoc)."""
    from .counties import apply_county, county_from_url, get_county

    if getattr(args, "url", None):
        apply_county(cfg, county_from_url(args.url))
    elif getattr(args, "county", None):
        county = get_county(args.county, cfg.data_dir)
        if county is None:
            raise SystemExit(
                f"[lookup] unknown county {args.county!r} — run "
                f"`python -m lookup counties` to list keys, or use --url")
        apply_county(cfg, county)


def cmd_run(args: argparse.Namespace) -> int:
    from .io_input import load_names
    from .runner import Runner
    from . import store

    cfg = load_config()
    _resolve_county(args, cfg)
    entries = load_names(args.input, cfg.max_names)
    if args.limit:
        entries = entries[: args.limit]

    label = args.label or f"{cfg.county_key}_{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir = Path(cfg.out_dir) / label
    print(f"[lookup] county: {cfg.county_name} ({cfg.county_key})")
    print(f"[lookup] run {label}: {len(entries)} name(s) -> {run_dir}")

    runner = Runner(cfg, run_dir=run_dir, live=True,
                    use_cache=not args.no_cache, resume=not args.no_resume)
    records, outcomes, summary = runner.run(entries)
    files = store.write_outputs(run_dir, records, outcomes, cfg,
                                label=label, summary=summary)

    for outcome in outcomes:
        print(f"[lookup] {outcome.name}: {outcome.status} — "
              f"{outcome.matched_count} matched, {len(outcome.parcel_ids)} exported")
        if outcome.error:
            print(f"[lookup] {outcome.name}: {outcome.error}")
        for pid, error in list(outcome.parcel_errors.items())[:3]:
            print(f"[lookup] parcel {pid}: {error}")
        if len(outcome.parcel_errors) > 3:
            print(f"[lookup] {len(outcome.parcel_errors) - 3} more parcel errors in {run_dir / 'run_log.md'}")
    print(f"[lookup] done in {summary['seconds']:.0f}s — address records found: "
          f"{summary['parcels']} "
          f"(ok {summary['ok']}, cached {summary['cached']}, "
          f"zero {summary['zero']}, partial {summary.get('partial', 0)}, failed {summary['failed']})")
    for f in files:
        print(f"  - {f}")
    return 2 if summary["failed"] or summary.get("partial") else 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    cfg = load_config()
    cfg.host = args.host or cfg.host
    cfg.port = args.port or cfg.port
    print(f"[lookup] API listening on http://{cfg.host}:{cfg.port} "
          f"(POST /jobs [with optional \"county\"], GET /counties, "
          f"GET /jobs/{{id}})")
    serve(cfg)
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    from .counties import apply_county, county_from_url, get_county
    from .probe import run_probe

    cfg = load_config()
    if args.url:
        county = county_from_url(args.url, name=args.save_name)
    elif args.county:
        county = get_county(args.county, cfg.data_dir)
        if county is None:
            raise SystemExit(f"[lookup] unknown county {args.county!r} — run "
                             f"`python -m lookup counties` or use --url")
    else:
        raise SystemExit("[lookup] probe needs --county KEY or --url URL "
                         "(omit --county on the default entry to re-verify it)")
    apply_county(cfg, county)
    return run_probe(cfg, county, probe_name=args.name,
                     save=args.save, save_name=args.save_name)


def cmd_counties(_args: argparse.Namespace) -> int:
    from .counties import BUILTIN_REGISTRY, list_counties, user_registry_path

    cfg = load_config()
    user_path = user_registry_path(cfg.data_dir)
    print(f"Registered counties (built-in: {BUILTIN_REGISTRY}; "
          f"user: {user_path}{' — not created yet' if not user_path.exists() else ''}):\n")
    counties = list_counties(cfg.data_dir)
    review_count = sum(c.verification_status == "needs_review" for c in counties)
    for c in counties:
        marker = " [user]" if user_path.exists() and c.source and "probe" in c.source else ""
        review = " [needs review]" if c.verification_status == "needs_review" else ""
        print(f"  {c.key:<18} {c.name:<26} {c.search_url}{marker}{review}")
    print(f"\n{len(counties)} counties registered; {review_count} need sample field review.")
    print("\nRun a county:  --county KEY    ·  try any qPublic site:  --url URL"
          "\nVerify first:  python -m lookup probe --county KEY --save")
    return 0


def cmd_dry_run(args: argparse.Namespace) -> int:
    from .io_input import load_names
    from .runner import make_candidates

    cfg = load_config()
    _resolve_county(args, cfg)
    entries = load_names(args.input, cfg.max_names)
    if args.limit:
        entries = entries[: args.limit]
    print(f"[lookup] dry-run for {cfg.county_name} ({cfg.county_key}): "
          f"{len(entries)} name(s), no network access will be made\n")
    for e in entries:
        print(f"  {e.name}" + (f"  (case_id={e.case_id})" if e.case_id else ""))
        for c in make_candidates(e.name):
            print(f"      -> search query: {c!r}")
    print(f"\nplan: {len(entries)} names x ~{2}-{4} candidates; "
          f"politeness delay {cfg.name_delay}s between names; "
          f"~{len(entries) * 8}-{len(entries) * 15}s estimated runtime")
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    from .selftest import run as selftest_run

    return selftest_run()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lookup",
        description="Batch owner-name lookup on qPublic county sites "
                    "(multi-county; default Paulding County GA)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run a live batch lookup")
    _add_input_arg(p_run)
    _add_county_args(p_run)
    p_run.add_argument("--out", default=None, help="output root dir")
    p_run.add_argument("--label", default=None, help="run label (dir name)")
    p_run.add_argument("--no-cache", action="store_true",
                       help="ignore the result cache")
    p_run.add_argument("--no-resume", action="store_true",
                       help="start fresh (ignore previous checkpoint)")
    p_run.set_defaults(func=cmd_run)

    p_serve = sub.add_parser("serve", help="start the HTTP API service")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.set_defaults(func=cmd_serve)

    p_probe = sub.add_parser(
        "probe", help="verify a county end-to-end (1 search + 1 detail)")
    _add_county_args(p_probe)
    p_probe.add_argument("--name", default=None,
                         help="test name to search (default: county sample)")
    p_probe.add_argument("--save", action="store_true",
                         help="save the verified county to data/counties.json")
    p_probe.add_argument("--save-name", default=None,
                         help="display name for the saved entry")
    p_probe.set_defaults(func=cmd_probe)

    p_cnt = sub.add_parser("counties", help="list registered counties")
    p_cnt.set_defaults(func=cmd_counties)

    p_dry = sub.add_parser("dry-run", help="validate input and show the plan")
    _add_input_arg(p_dry)
    _add_county_args(p_dry)
    p_dry.set_defaults(func=cmd_dry_run)

    p_self = sub.add_parser("selftest", help="offline self-test (no network)")
    p_self.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    if args.cmd == "run" and args.out:
        os.environ["LOOKUP_OUT_DIR"] = args.out
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
