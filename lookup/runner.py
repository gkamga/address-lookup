"""Runner: orchestrates a batch run over the input names.

Per name: candidate generation -> optional typeahead variants -> postback
search (paginated) -> detail fetch per new parcel -> extraction -> cache.
Progress is checkpointed (state.json + records.json) after every name, so a
crashed or interrupted run can be resumed without re-searching anything.
"""
from __future__ import annotations

import json
import hashlib
import time
from pathlib import Path
from urllib.parse import urljoin

from .config import Config
from .cancellation import LookupPaused
from .extract import build_record, parse_detail
from .io_input import NameEntry
from .models import NameOutcome, ParcelRecord
from .search import (default_controls, discover_controls, fetch_detail,
                     search_candidates, typeahead_variants)
from .validation import (ExtractionError, engine_version, records_valid,
                         result_context, validate_detail)

_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "md", "esq", "phd"}


def make_candidates(raw: str) -> list[str]:
    """Heuristic query candidates from one input name (deduped, capped at 4).

    "Last, First" -> ["Last First", "Last", "First Last"];
    "First Last"  -> ["First Last", "Last"].
    The raw comma form is never searched: a literal comma breaks the
    WebForms owner search.
    """
    name = " ".join(raw.split())
    cands: list[str] = []

    def add(s: str) -> None:
        s = " ".join(s.split()).strip(", ")
        if len(s) >= 2 and s.lower() not in {c.lower() for c in cands}:
            cands.append(s)

    if "," in name:
        last, _, first = name.partition(",")
        add(f"{last} {first}")
        add(last)
        if first:
            add(f"{first} {last}")
    else:
        add(name)
        parts = [p for p in name.split() if p.strip(".").lower() not in _NAME_SUFFIXES]
        if len(parts) >= 2:
            add(parts[-1])
    return cands[:4]


class Runner:
    def __init__(self, cfg: Config, run_dir: Path | str, live: bool = True,
                 use_cache: bool = True, resume: bool = True,
                 progress_cb=None, checkpoint_backend=None, should_stop=None,
                 detail_progress_cb=None):
        self.cfg = cfg
        self.run_dir = Path(run_dir)
        self.raw_dir = self.run_dir / "raw"
        self.live = live
        self.use_cache = use_cache
        self.resume = resume
        self.progress_cb = progress_cb
        self.checkpoint_backend = checkpoint_backend
        self.should_stop = should_stop or (lambda: False)
        self.detail_progress_cb = detail_progress_cb
        self.paused = False
        self.records: list[ParcelRecord] = []
        self.state: dict[str, dict] = {}
        self._session = None
        self._controls: dict | None = None      # per-county page controls
        self.controls_info: dict = {}           # for the run log
        self.cache_removed = 0

    # -- session ---------------------------------------------------------------

    def _get_session(self):
        if self._session is None:
            from .session import BrowserSession  # lazy: needs playwright

            session = BrowserSession(self.cfg, should_stop=self.should_stop)
            try:
                session.start()
            except Exception:
                session.close(on_error=True)
                raise
            self._session = session
        return self._session

    def _get_controls(self) -> dict:
        """Live-discover the county page controls (cached per session)."""
        if self._controls is None:
            if self.live:
                self._controls = discover_controls(self._get_session(), self.cfg)
                raw = self._controls.get("raw") or {}
                self.controls_info = {
                    "name_input_id": self._controls["name_input_id"],
                    "search": self._controls["search"],
                    "grid_id": raw.get("grid") or "",
                }
            else:
                self._controls = default_controls(self.cfg)
        return self._controls

    def _close_session(self, on_error: bool = False) -> None:
        if self._session is not None:
            self._session.close(on_error=on_error)
            self._session = None
        self._controls = None  # re-discover for a fresh session

    # -- checkpointing ---------------------------------------------------------

    def _load_checkpoint(self) -> None:
        rec_file = self.run_dir / "records.json"
        state_file = self.run_dir / "state.json"
        self.records, self.state = [], {}
        if not self.resume:
            return
        if self.checkpoint_backend is not None:
            data = self.checkpoint_backend.load()
            if not data:
                return
            if (data.get("engine_version") != engine_version()
                    or data.get("context") != result_context(self.cfg)
                    or not 0 <= (time.time() - data.get("ts", 0)) / 3600 <= self.cfg.cache_ttl_hours):
                return
            records = data.get("records", [])
            if records_valid(records, [record["parcel_id"] for record in records]):
                self.records = [ParcelRecord.from_dict(record) for record in records]
                self.state = data.get("state", {})
            return
        try:
            meta = json.loads((self.run_dir / "checkpoint.json").read_text())
            records_text = rec_file.read_text(encoding="utf-8")
            state_text = state_file.read_text(encoding="utf-8")
            age_h = (time.time() - meta.get("ts", 0)) / 3600
            if (meta.get("engine_version") != engine_version()
                    or meta.get("context") != result_context(self.cfg)
                    or not 0 <= age_h <= self.cfg.cache_ttl_hours
                    or meta.get("records_sha256") != _digest(records_text)
                    or meta.get("state_sha256") != _digest(state_text)):
                return
            data = json.loads(records_text)
            state = json.loads(state_text)
            if not records_valid(data, [d["parcel_id"] for d in data]):
                return
            records = [ParcelRecord.from_dict(d) for d in data]
            for name, done in state.items():
                if done.get("status") in {"ok", "zero", "cached"}:
                    expected = set(done["parcel_ids"])
                    actual = {r.parcel_id for r in records if name in r.matched_names}
                    if expected != actual:
                        return
            self.records, self.state = records, state
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return  # Legacy, incomplete or corrupt checkpoints must be re-fetched.

    def _checkpoint(self) -> None:
        if self.checkpoint_backend is not None:
            self.checkpoint_backend.save(self.cfg, self.records, self.state)
            return
        self.run_dir.mkdir(parents=True, exist_ok=True)
        records_text = json.dumps([r.to_dict() for r in self.records], ensure_ascii=False)
        state_text = json.dumps(self.state, ensure_ascii=False)
        (self.run_dir / "records.json").write_text(records_text, encoding="utf-8")
        (self.run_dir / "state.json").write_text(state_text, encoding="utf-8")
        # Written last: a crash between files cannot create a trusted checkpoint.
        (self.run_dir / "checkpoint.json").write_text(json.dumps({
            "ts": time.time(),
            "engine_version": engine_version(), "context": result_context(self.cfg),
            "records_sha256": _digest(records_text), "state_sha256": _digest(state_text),
        }), encoding="utf-8")

    # -- main loop ---------------------------------------------------------------

    def run(self, entries: list[NameEntry]) -> tuple[list[ParcelRecord],
                                                     list[NameOutcome], dict]:
        t_start = time.time()
        if self.live:
            from .store import cache_prune
            self.cache_removed = cache_prune(self.cfg)
        self._load_checkpoint()
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self._checkpoint()
        outcomes: list[NameOutcome] = []
        resumed = bool(self.state)

        for entry in entries:
            if self.should_stop():
                self.paused = True
                break
            done = self.state.get(entry.name, {})
            if self.resume and done.get("status") in {"ok", "zero", "cached"}:
                outcomes.append(NameOutcome.from_dict(done))
                continue

            t0 = time.time()
            outcome = NameOutcome(name=entry.name, case_id=entry.case_id)
            try:
                self._process_name(entry, outcome)
            except LookupPaused:
                outcome.parcel_ids = [r.parcel_id for r in self.records if entry.name in r.matched_names]
                outcome.status = "paused"
                self.paused = True
            except Exception as exc:  # per-name isolation
                outcome.parcel_ids = [r.parcel_id for r in self.records
                                      if entry.name in r.matched_names]
                outcome.status = "partial" if outcome.parcel_ids else "failed"
                outcome.error = f"{type(exc).__name__}: {exc}"
                self._close_session(on_error=True)  # fresh session next name
            outcome.seconds = round(time.time() - t0, 1)
            self.state[entry.name] = outcome.to_dict()
            self._checkpoint()
            outcomes.append(outcome)
            if self.progress_cb:
                self.progress_cb(entry.name, outcome)
            if self.paused:
                break
            self._sleep(self.cfg.name_delay)

        self._close_session()
        summary = self._summary(outcomes, seconds=time.time() - t_start,
                                resumed=resumed, total=len(entries))
        return self.records, outcomes, summary

    def _check_stop(self):
        if self.should_stop():
            raise LookupPaused()

    def _sleep(self, seconds):
        if self.detail_progress_cb is None and self.checkpoint_backend is None:
            time.sleep(seconds)
            return
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not self.should_stop():
            time.sleep(min(.2, max(0, deadline - time.monotonic())))

    def _save_parcel_progress(self, entry, outcome):
        current = outcome.to_dict()
        current["status"] = "running"
        self.state[entry.name] = current
        self._checkpoint()

    def _activity(self, name, stage):
        if self.detail_progress_cb:
            self.detail_progress_cb(name, stage)

    def _process_name(self, entry: NameEntry, outcome: NameOutcome) -> None:
        cfg = self.cfg
        self._check_stop()
        self._activity(entry.name, "Searching owner records")

        # Cached result? (live runs only)
        if self.live and self.use_cache:
            hit = self._cache_lookup(entry, outcome)
            if hit:
                return

        candidates = make_candidates(entry.name)
        if cfg.variants:
            try:
                session = self._get_session()
                for cand in candidates[:2]:  # variants from the strongest queries
                    candidates += typeahead_variants(session, cand, cfg)
            except LookupPaused:
                raise
            except Exception:
                pass  # variant discovery is best-effort
        # dedupe, preserve order, cap
        seen: set[str] = set()
        candidates = [c for c in candidates
                      if not (c.lower() in seen or seen.add(c.lower()))]
        outcome.candidates = candidates

        found: dict[str, object] = {}
        session = self._get_session()
        controls = self._get_controls()
        for cand in candidates:
            self._check_stop()
            parcels, pages = search_candidates(session, cand, cfg, controls)
            outcome.per_candidate[cand] = len(parcels)
            for p in parcels:
                found.setdefault(p.parcel_id, p)
            self._sleep(cfg.page_delay)

        parcel_ids = list(found)[: cfg.max_parcels_per_name]
        outcome.matched_count = len(found)
        if len(found) > cfg.max_parcels_per_name:
            outcome.error = (
                f"capped at {cfg.max_parcels_per_name} parcels "
                f"({len(found)} matched; raise LOOKUP_MAX_PARCELS_PER_NAME)"
            )
        outcome.status = "ok" if parcel_ids else "zero"

        known = {r.parcel_id: r for r in self.records}
        for pid in parcel_ids:
            self._check_stop()
            self._activity(entry.name, f"Reading parcel {len(outcome.parcel_ids) + 1} of {len(parcel_ids)}")
            gp = found[pid]
            if pid in known:
                rec = known[pid]
            else:
                try:
                    rec = self._fetch_record(session, gp, entry.name)
                except LookupPaused:
                    raise
                except Exception as exc:
                    outcome.parcel_errors[pid] = f"{type(exc).__name__}: {exc}"
                    self._save_parcel_progress(entry, outcome)
                    self._sleep(cfg.detail_delay)
                    continue
                self.records.append(rec)
                known[pid] = rec
            if entry.name not in rec.matched_names:
                rec.matched_names.append(entry.name)
            outcome.parcel_ids.append(pid)
            self._save_parcel_progress(entry, outcome)
            self._sleep(cfg.detail_delay)

        if outcome.parcel_errors:
            outcome.status = "partial" if outcome.parcel_ids else "failed"
            errors = f"{len(outcome.parcel_errors)} of {len(parcel_ids)} selected parcels failed"
            outcome.error = f"{outcome.error}; {errors}" if outcome.error else errors

        # A partial query must be retried, but its individually validated rows
        # remain available in the output and checkpoint.
        if self.live and self.use_cache and not outcome.error and outcome.status in {"ok", "zero"}:
            from .store import cache_put
            cache_put(cfg, entry.name, outcome.parcel_ids,
                      [r.to_dict() for r in self.records
                       if entry.name in r.matched_names],
                      outcome.per_candidate, outcome.candidates)

    def _fetch_record(self, session, gp, name: str) -> ParcelRecord:
        if not gp.detail_href:
            raise ExtractionError(f"parcel {gp.parcel_id}: detail link is missing from search results")
        for attempt in range(self.cfg.request_retries + 1):
            self._check_stop()
            try:
                data = fetch_detail(session, gp.detail_href, self.cfg)
                (self.raw_dir / f"{_safe(gp.parcel_id)}.html").write_text(
                    data.get("html", ""), encoding="utf-8")
                (self.raw_dir / f"{_safe(gp.parcel_id)}.txt").write_text(
                    data.get("text", ""), encoding="utf-8")
                parsed = parse_detail(data.get("text", ""), html=data.get("html", ""))
                validate_detail(parsed, gp)
                return build_record(
                    parsed, source_url=urljoin(self.cfg.search_url, gp.detail_href),
                    matched_names=[name], parcel_id=gp.parcel_id)
            except LookupPaused:
                raise
            except Exception:
                self._check_stop()
                if attempt == self.cfg.request_retries:
                    raise
                try:
                    session.ensure_ready()
                except Exception:
                    pass
                self._sleep(self.cfg.detail_delay)
        raise AssertionError("detail retry loop ended without a result")

    def _cache_lookup(self, entry: NameEntry, outcome: NameOutcome) -> bool:
        from .store import cache_get

        hit = cache_get(self.cfg, entry.name)
        if not hit:
            return False
        outcome.status = "cached"
        outcome.candidates = hit.get("candidates", [])
        outcome.per_candidate = hit.get("per_candidate", {})
        outcome.parcel_ids = hit.get("parcel_ids", [])
        outcome.matched_count = len(outcome.parcel_ids)
        known = {r.parcel_id for r in self.records}
        for d in hit.get("records", []):
            rec = ParcelRecord.from_dict(d)
            if rec.parcel_id in known:
                existing = next(r for r in self.records if r.parcel_id == rec.parcel_id)
                if entry.name not in existing.matched_names:
                    existing.matched_names.append(entry.name)
            else:
                rec.matched_names = [entry.name]
                self.records.append(rec)
                known.add(rec.parcel_id)
        return True

    def _summary(self, outcomes: list[NameOutcome], seconds: float,
                 resumed: bool, total: int) -> dict:
        by = {"ok": 0, "zero": 0, "partial": 0, "failed": 0, "cached": 0}
        for o in outcomes:
            by[o.status] = by.get(o.status, 0) + 1
        return {
            "names_total": total,
            "ok": by["ok"], "zero": by["zero"],
            "failed": by["failed"], "cached": by["cached"],
            "partial": by["partial"],
            "parcels": len({r.parcel_id for r in self.records}),
            "seconds": seconds,
            "resumed": resumed,
            "county_key": self.cfg.county_key,
            "county_name": self.cfg.county_name,
            "search_url": self.cfg.search_url,
            "controls": dict(self.controls_info) if self.controls_info else {},
            "cache_removed": self.cache_removed,
            "paused": self.paused,
        }


def _safe(pid: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in pid) or "unknown"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
