"""Regressions for real layouts and for refusing to reuse failed results."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from lookup import store
from lookup.config import Config
from lookup.extract import build_record, parse_detail
from lookup.io_input import NameEntry
from lookup.models import GridParcel
from lookup.runner import Runner
from lookup.search import _next_pager, _validated_grid, parse_grid_result, search_candidates
from lookup.validation import ExtractionError, validate_detail

FIXTURES = Path(__file__).resolve().parent.parent / "lookup" / "fixtures"


@pytest.mark.parametrize("filename,pid,address,city,zip_code,subdivision", [
    ("detail_cobb.txt", "16051200310", "2920 ROCKBRIDGE RD", "MARIETTA", "30066", "PIEDMONT HILLS"),
    ("detail_cobb_personal.txt", "M18804849", "750 SIX FLAGS RD LOT 278 AUSTELL GA 30168",
     "AUSTELL", "30168", "Not shown on site"),
])
def test_cobb_captured_layouts(filename, pid, address, city, zip_code, subdivision):
    parsed = parse_detail((FIXTURES / filename).read_text())
    validate_detail(parsed, GridParcel(pid))
    record = build_record(parsed)
    assert record.parcel_id == pid
    assert record.property_address == address
    assert record.city == city and record.state == "GA"
    assert record.zip_code == zip_code and record.subdivision == subdivision
    assert record.owners
    assert not any("mailing address differs" in note for note in record.notes)


def test_nonstandard_zip_suffix_does_not_hide_owner_or_discard_valid_postal_fields():
    parsed = parse_detail((FIXTURES / "detail_cobb_nonstandard_zip.txt").read_text())
    validate_detail(parsed, GridParcel("01014502840", address="311 PARK RIDGE CIR"))
    record = build_record(parsed)
    assert record.owners == ["SMITH BARBARA E"]
    assert (record.city, record.state, record.zip_code) == ("MARIETTA", "GA", "30068")
    assert parsed.mailing_city_line == "MARIETTA GA 30068 0"
    assert any("nonstandard ZIP extension (0)" in note for note in record.notes)


def test_gwinnett_primary_owner_and_grid_without_subdivision():
    grid = _validated_grid({"rows": [
        ["", "Parcel ID", "Alt Id", "Owner", "Property Address", "Acres", "Map", "B_RawParcelID"],
        ["", "R5117 419", "3393678", "BAH AMADOU", "165 CLAIRIDGE LN", "0.13", "Map", "R5117 419"],
    ], "links": [{"href": "Application.aspx?PageTypeID=4&KeyValue=R5117+419"}]})[0]
    assert grid.subdivision == ""
    parsed = parse_detail((FIXTURES / "detail_gwinnett.txt").read_text())
    validate_detail(parsed, grid)
    record = build_record(parsed)
    assert record.owners == ["BAH AMADOU"]
    assert record.property_address == "165 CLAIRIDGE LN LAWRENCEVILLE, GA 30046"
    assert (record.city, record.state, record.zip_code) == ("LAWRENCEVILLE", "GA", "30046-7730")
    assert record.subdivision == "Not shown on site"
    assert not any("mailing address differs" in note for note in record.notes)


def test_gwinnett_single_match_preserves_all_owners_and_incomplete_zip_extension():
    parsed = parse_detail((FIXTURES / "detail_gwinnett_single.txt").read_text(),
                          html=(FIXTURES / "ownership_gwinnett.html").read_text())
    validate_detail(parsed, GridParcel("R7024 368"))
    record = build_record(parsed)
    assert record.owners == ["DOUMBOUYA OUMAR", "SOW MARIAME SHERAZAD"]
    assert (record.city, record.state, record.zip_code) == ("LAWRENCEVILLE", "GA", "30043")
    assert any("empty ZIP extension" in note for note in record.notes)
    assert not any("mailing address differs" in note for note in record.notes)


@pytest.mark.parametrize("html", [
    '<table id="other_gvwOwners"><tr><th>Owner Name</th></tr><tr><td>WRONG OWNER</td></tr></table>',
    '<table id="other_gvwOwners"><tr><th>Owner Name</th><th>Percent Interest</th></tr><tr><td></td><td>100%</td></tr></table>',
])
def test_ownership_table_disagreement_or_missing_name_is_rejected(html):
    parsed = parse_detail((FIXTURES / "detail_gwinnett_single.txt").read_text(), html=html)
    with pytest.raises(ExtractionError, match="ownership table"):
        validate_detail(parsed, GridParcel("R7024 368"))


@pytest.mark.parametrize("wrong_id", [False, True])
def test_search_accepts_only_validated_single_match_reports(monkeypatch, wrong_id):
    from lookup import search as module

    class Session:
        def eval(self, script, arg=None):
            if script == module.SEARCH_POSTBACK_JS:
                return "<html>captured report</html>"
            assert script == module.PARSE_GRID_JS
            return {"rows": [], "zero": False, "detail": {
                "href": "https://qpublic.schneidercorp.com/Application.aspx?PageTypeID=4&KeyValue=R7024+368",
                "parcel_id": "wrong" if wrong_id else "R7024 368",
            }}

    monkeypatch.setattr(module, "fetch_detail", lambda *args: {
        "text": (FIXTURES / "detail_gwinnett_single.txt").read_text(),
        "html": (FIXTURES / "ownership_gwinnett.html").read_text(),
    })
    if wrong_id:
        with pytest.raises(ExtractionError, match="does not match"):
            search_candidates(Session(), "Oumar", Config())
    else:
        parcels, pages = search_candidates(Session(), "Oumar", Config())
        assert pages == 1 and len(parcels) == 1
        assert parcels[0].parcel_id == "R7024 368"
        assert parcels[0].owner == "DOUMBOUYA OUMAR; SOW MARIAME SHERAZAD"


def test_blank_summary_value_does_not_swallow_next_label():
    parsed = parse_detail("Summary\nParcel Number\n1\nLocation Address\nZip Code\n30132\n")
    assert parsed.address_label_found and not parsed.location_address
    assert parsed.zip_code == "30132"


def test_wrong_parcel_and_unsupported_layout_are_rejected():
    parsed = parse_detail((FIXTURES / "detail_cobb.txt").read_text())
    with pytest.raises(ExtractionError, match="does not match"):
        validate_detail(parsed, GridParcel("999"))
    with pytest.raises(ExtractionError, match="Summary section not found"):
        validate_detail(parse_detail("Error loading report"), GridParcel("16051200310"))
    with pytest.raises(ExtractionError, match="address disagrees"):
        validate_detail(parsed, GridParcel("16051200310", address="77 WRONG STREET"))
    parsed.subdivision = ""
    with pytest.raises(ExtractionError, match="grid shows a subdivision"):
        validate_detail(parsed, GridParcel("16051200310", subdivision="PIEDMONT HILLS"))


def test_ambiguous_search_response_is_not_zero_results():
    with pytest.raises(ExtractionError, match="no-results message"):
        _validated_grid({"rows": [], "zero": False})
    assert _validated_grid({"rows": [], "zero": True}) == []


def test_parcel_href_matching_does_not_use_id_prefix():
    parsed = {"rows": [["", "123", "", "OWNER", "STREET"]], "links": [
        {"href": "Application.aspx?KeyValue=1234", "label": ""},
        {"href": "Application.aspx?KeyValue=123", "label": ""},
    ]}
    assert parse_grid_result(parsed)[0].detail_href.endswith("KeyValue=123")


def test_pagination_moves_forward_and_does_not_return_to_page_one():
    def pager(number):
        return {"target": "grid", "argument": "Page$" + str(number), "label": str(number)}

    assert _next_pager({"pagers": [pager(1), pager(3)]}, 2, set()) == pager(3)
    assert _next_pager({"pagers": [pager(1), pager(2)]}, 3, set()) is None


@pytest.mark.parametrize("filename", ["detail_sample.txt", "detail_walker.txt"])
def test_other_captured_county_layouts_still_pass_validation(filename):
    parsed = parse_detail((FIXTURES / filename).read_text())
    validate_detail(parsed, GridParcel(parsed.parcel_number, address=parsed.location_address))


def _record():
    return build_record(parse_detail((FIXTURES / "detail_cobb.txt").read_text()),
                        source_url="https://example.test/parcel/16051200310", matched_names=["Koffi"])


def test_cache_cleanup_across_counties_and_source_changes(tmp_path, monkeypatch):
    cfg = Config(data_dir=str(tmp_path), county_key="cobb-ga")
    other = replace(cfg, county_key="other-county")
    record = _record()
    for config in (cfg, other):
        store.cache_put(config, "Koffi", [record.parcel_id], [record.to_dict()], {"Koffi": 1}, ["Koffi"])
    legacy = store.cache_path(cfg, "Legacy")
    legacy.write_text(json.dumps({"ts": 99999999999, "records": [], "parcel_ids": []}))
    corrupt = legacy.parent / "corrupt.json"
    corrupt.write_text("broken JSON")
    assert store.cache_prune(cfg) == 2
    assert store.cache_get(cfg, "Koffi")
    # A changed source URL invalidates just that county's affected entry.
    assert store.cache_get(replace(cfg, search_url="https://other.test"), "Koffi") is None
    assert not store.cache_path(cfg, "Koffi").exists()
    assert store.cache_get(other, "Koffi")
    monkeypatch.setattr(store, "engine_version", lambda: "next-code-version")
    assert store.cache_prune(cfg) == 1
    assert not store.cache_path(other, "Koffi").exists()


def test_incomplete_cached_parcel_set_is_deleted(tmp_path):
    cfg = Config(data_dir=str(tmp_path))
    record = _record()
    store.cache_put(cfg, "Koffi", [record.parcel_id], [record.to_dict()], {"Koffi": 1}, ["Koffi"])
    path = store.cache_path(cfg, "Koffi")
    payload = json.loads(path.read_text())
    payload["parcel_ids"].append("another-parcel")
    path.write_text(json.dumps(payload))
    assert store.cache_get(cfg, "Koffi") is None
    assert not path.exists()


def test_checkpoint_from_old_code_or_another_county_is_not_resumed(tmp_path):
    cfg = Config(name_delay=0)
    runner = Runner(cfg, tmp_path, live=False)
    runner.records = [_record()]
    runner.state = {"Koffi": {"status": "ok", "parcel_ids": [runner.records[0].parcel_id]}}
    runner._checkpoint()
    fresh = Runner(cfg, tmp_path, live=False)
    fresh._load_checkpoint()
    assert len(fresh.records) == 1
    other = Runner(replace(cfg, county_key="other"), tmp_path, live=False)
    other._load_checkpoint()
    assert other.records == [] and other.state == {}
    meta_path = tmp_path / "checkpoint.json"
    meta = json.loads(meta_path.read_text())
    meta["engine_version"] = "old-code"
    meta_path.write_text(json.dumps(meta))
    fresh._load_checkpoint()
    assert fresh.records == [] and fresh.state == {}


def test_expired_or_modified_checkpoint_cannot_restore_old_rows(tmp_path):
    cfg = Config(name_delay=0)
    runner = Runner(cfg, tmp_path, live=False)
    runner.records = [_record()]
    runner._checkpoint()
    fresh = Runner(cfg, tmp_path, live=False)
    meta_path = tmp_path / "checkpoint.json"
    metadata = json.loads(meta_path.read_text())
    metadata["ts"] = 0
    meta_path.write_text(json.dumps(metadata))
    fresh._load_checkpoint()
    assert fresh.records == []
    runner._checkpoint()
    (tmp_path / "records.json").write_text("[]")
    fresh._load_checkpoint()
    assert fresh.records == []


def test_failed_parcel_keeps_valid_rows_and_resume_retries_only_that_parcel(tmp_path, monkeypatch):
    from lookup import runner as module

    cfg = Config(name_delay=0, page_delay=0, detail_delay=0, request_retries=1,
                 variants=False, data_dir=str(tmp_path / "data"))
    runner = Runner(cfg, tmp_path / "out", resume=False)

    class Session:
        def close(self, **kwargs):
            pass

        def ensure_ready(self):
            pass

    monkeypatch.setattr(runner, "_get_session", lambda: Session())
    monkeypatch.setattr(runner, "_get_controls", lambda: {})
    monkeypatch.setattr(module, "search_candidates", lambda *args: ([
        GridParcel("16051200310", detail_href="good"), GridParcel("999", detail_href="bad"),
        GridParcel("M18804849", detail_href="good_after_failure"),
    ], 1))
    good_text = (FIXTURES / "detail_cobb.txt").read_text()
    personal = (FIXTURES / "detail_cobb_personal.txt").read_text()
    monkeypatch.setattr(module, "fetch_detail", lambda session, href, cfg: {
        "text": {"good": good_text, "good_after_failure": personal}.get(href, "Unsupported report"),
        "html": "<html>saved</html>",
    })
    records, outcomes, summary = runner.run([NameEntry("Koffi")])
    assert len(records) == 2 and outcomes[0].status == "partial" and summary["partial"] == 1
    assert outcomes[0].parcel_ids == ["16051200310", "M18804849"]
    assert "Summary section not found" in outcomes[0].parcel_errors["999"]
    assert not store.cache_path(cfg, "Koffi").exists()
    assert (runner.raw_dir / "999.txt").read_text() == "Unsupported report"
    assert len(json.loads((runner.run_dir / "records.json").read_text())) == 2
    attempts = []

    def fetch_fixed(session, href, cfg):
        attempts.append(href)
        return {"text": good_text.replace("16051200310", "999"), "html": "<html>fixed</html>"}

    monkeypatch.setattr(module, "fetch_detail", fetch_fixed)
    resumed = Runner(cfg, runner.run_dir)
    monkeypatch.setattr(resumed, "_get_session", lambda: Session())
    monkeypatch.setattr(resumed, "_get_controls", lambda: {})
    records, outcomes, summary = resumed.run([NameEntry("Koffi")])
    assert attempts == ["bad"]
    assert len(records) == 3 and outcomes[0].status == "ok"
    assert store.cache_get(cfg, "Koffi")


@pytest.mark.parametrize("unreadable", [True, False])
def test_all_failed_and_capped_queries_are_never_cached_as_complete(tmp_path, monkeypatch, unreadable):
    from lookup import runner as module

    cfg = Config(name_delay=0, page_delay=0, detail_delay=0, request_retries=0,
                 variants=False, max_parcels_per_name=1, data_dir=str(tmp_path / "data"))
    runner = Runner(cfg, tmp_path / "out", resume=False)
    monkeypatch.setattr(runner, "_get_session", lambda: object())
    monkeypatch.setattr(runner, "_get_controls", lambda: {})
    monkeypatch.setattr(module, "search_candidates", lambda *args: ([
        GridParcel("16051200310", detail_href="one"), GridParcel("other", detail_href="two"),
    ], 1))
    good = (FIXTURES / "detail_cobb.txt").read_text()
    monkeypatch.setattr(module, "fetch_detail", lambda *args: {
        "text": "Unknown layout" if unreadable else good, "html": "<html>saved</html>",
    })
    records, outcomes, summary = runner.run([NameEntry("Koffi")])
    outcome = outcomes[0]
    assert outcome.matched_count == 2 and "capped at 1" in outcome.error
    assert not store.cache_path(cfg, "Koffi").exists()
    if unreadable:
        assert not records and outcome.status == "failed" and summary["failed"] == 1
        assert "16051200310" in outcome.parcel_errors
    else:
        assert len(records) == 1 and outcome.status == "ok"


def _partial_failure():
    from lookup.models import NameOutcome
    outcomes = [NameOutcome(name="Koffi", status="failed", error="Unsupported detail layout"),
                NameOutcome(name="Nobody", status="zero")]
    summary = {"seconds": 0, "parcels": 0, "ok": 0, "cached": 0, "failed": 1, "zero": 1}
    return [], outcomes, summary


def test_cli_reports_failure_when_only_one_name_fails(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from lookup import cli
    names = tmp_path / "names.csv"
    names.write_text("owner_name\nKoffi\nNobody\n")
    monkeypatch.setattr(cli, "load_config", lambda: Config(out_dir=str(tmp_path)))
    monkeypatch.setattr(Runner, "run", lambda *args: _partial_failure())
    args = SimpleNamespace(input=str(names), label="partial", limit=None,
                           no_cache=False, no_resume=False)
    assert cli.cmd_run(args) == 2
    assert "Koffi: Unsupported detail layout" in capsys.readouterr().out


def test_cli_partial_status_returns_nonzero_and_prints_failed_parcel(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from lookup import cli
    from lookup.models import NameOutcome
    names = tmp_path / "names.csv"
    names.write_text("owner_name\nKoffi\nNobody\n")
    monkeypatch.setattr(cli, "load_config", lambda: Config(out_dir=str(tmp_path)))
    outcome = NameOutcome(name="Koffi", status="partial", matched_count=2000,
                          parcel_ids=["valid"], parcel_errors={"bad": "Unreadable detail"})
    monkeypatch.setattr(Runner, "run", lambda *args: (
        [], [outcome], {"seconds": 0, "parcels": 1, "ok": 0, "cached": 0,
                       "failed": 0, "partial": 1, "zero": 0}))
    args = SimpleNamespace(input=str(names), label="partial", limit=None,
                           no_cache=False, no_resume=False)
    assert cli.cmd_run(args) == 2
    output = capsys.readouterr().out
    assert "2000 matched, 1 exported" in output and "parcel bad: Unreadable detail" in output


def test_api_job_reports_extraction_errors(tmp_path, monkeypatch):
    import threading
    from lookup.jobs import JobStore
    from lookup.worker import run_job
    cfg = Config(data_dir=str(tmp_path))
    store = JobStore(cfg)
    preview = store.preview("owner", "cobb-ga", "names.csv", [NameEntry("Koffi"), NameEntry("Nobody")], {}, b"owner_name\nKoffi\nNobody\n")
    store.submit(preview["id"], "owner")
    row = store.claim()
    monkeypatch.setattr(Runner, "run", lambda *args: _partial_failure())
    run_job(store, row, threading.Event())
    job = store.get(row["id"], "owner")
    assert job["status"] == "failed"
    assert "Retry unfinished work" in job["error"]
    with store.connection() as db:
        raw_error = db.execute("SELECT error FROM jobs WHERE id=?", (row["id"],)).fetchone()[0]
    assert "Koffi: Unsupported detail layout" in raw_error
