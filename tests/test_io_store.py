"""Unit tests for grid parsing (python side), input loading, and outputs."""
from __future__ import annotations

import pytest

from lookup.io_input import load_names, names_from_list
from lookup.models import NameOutcome, ParcelRecord
from lookup.runner import make_candidates
from lookup.search import parse_grid_result
from lookup import store


# --- grid parsing (header mapping + detail-link pairing) ----------------------

def test_parse_grid_header_mapping_and_links():
    parsed = {
        "zero": False,
        "rows": [
            ["", "Parcel ID", "Real Key / Account", "Owner", "Property Address",
             "Acres", "Lot Number", "Subdivision", "Map"],
            ["", "147.3.2.059.0000", "82152", "KOUMEDI ABLA DELALI",
             "197 HIGH POINT WAY", "0.1", "265", "HIGHLAND FALLS PHS 5", "MAP"],
            ["", "035.1.3.002.0000", "99999", "KOFFI JOSEPH",
             "1 SOME ST", "0.2", "10", "", "MAP"],
        ],
        "links": [
            {"label": "147.3.2.059.0000",
             "href": "/Application.aspx?AppID=689&PageTypeID=4&Q=tok&KeyValue=147.3.2.059.0000"},
            {"label": "035.1.3.002.0000",
             "href": "/Application.aspx?AppID=689&PageTypeID=4&Q=tok&KeyValue=035.1.3.002.0000"},
        ],
        "pagers": [],
    }
    parcels = parse_grid_result(parsed)
    assert [p.parcel_id for p in parcels] == ["147.3.2.059.0000", "035.1.3.002.0000"]
    assert parcels[0].owner == "KOUMEDI ABLA DELALI"
    assert parcels[0].address == "197 HIGH POINT WAY"
    assert parcels[0].subdivision == "HIGHLAND FALLS PHS 5"
    assert "KeyValue=147.3.2.059.0000" in parcels[0].detail_href
    # header row dropped, empty subdivision tolerated
    assert len(parcels) == 2


def test_parse_grid_fallback_columns_when_header_missing():
    parsed = {"rows": [["", "999.9.9.999.0000", "1", "OWNER X", "ADDR", "", "1", "SUB", ""]],
              "links": [], "pagers": [], "zero": False}
    parcels = parse_grid_result(parsed)
    assert parcels[0].parcel_id == "999.9.9.999.0000"
    assert parcels[0].owner == "OWNER X"


def test_parse_grid_dedupes_and_handles_zero():
    parsed = {"rows": [["", "111.0.0.001.0000", "", "A", "", "", "", "", ""]],
              "links": [], "pagers": [], "zero": True}
    dup = {"rows": [["", "111.0.0.001.0000", "", "A", "", "", "", "", ""]],
           "links": [], "pagers": [], "zero": True}
    assert len(parse_grid_result(parsed)) == 1
    assert len(parse_grid_result(dup)) == 1


def test_parse_grid_pairs_space_padded_keyvalues():
    """Walker-style parcel IDs: padded spaces appear as '+' in hrefs."""
    parsed = {
        "rows": [
            ["", "Parcel ID", "Real Key / Account", "Owner", "Property Address",
             "Acres", "Lot Number", "Subdivision", "Map", "B_RawParcelID"],
            ["", "0006 017A", "12345", "SMITH CARLOS C", "1025 MOUNT OLIVE RD",
             "0.99", "", "", "Map", "0006 017A"],
        ],
        "links": [{"label": "",
                   "href": "/Application.aspx?AppID=695&PageTypeID=4&Q=1&KeyValue=0006+++++017A"}],
        "pagers": [], "zero": False,
    }
    parcels = parse_grid_result(parsed)
    assert parcels[0].parcel_id == "0006 017A"
    assert "KeyValue=0006+++++017A" in parcels[0].detail_href


# --- candidate generation ------------------------------------------------------

def test_make_candidates_comma_form():
    assert make_candidates("Koffi, Joseph") == \
        ["Koffi Joseph", "Koffi", "Joseph Koffi"]


def test_make_candidates_plain_form_and_suffixes():
    assert make_candidates("Joseph Koffi Jr") == ["Joseph Koffi Jr", "Koffi"]
    assert make_candidates("Koffi") == ["Koffi"]


# --- input loading --------------------------------------------------------------

def test_load_names_csv(tmp_path):
    f = tmp_path / "names.csv"
    f.write_text('owner_name,case_id\n"Koffi, Joseph",c1\nKoffi,c2\n\n', encoding="utf-8")
    entries = load_names(f)
    assert [(e.name, e.case_id) for e in entries] == \
        [("Koffi, Joseph", "c1"), ("Koffi", "c2")]


def test_load_names_csv_without_case_id(tmp_path):
    f = tmp_path / "names.csv"
    f.write_text('owner_name\n"Koffi, Joseph"\nKoffi\n', encoding="utf-8")
    entries = load_names(f)
    assert [(e.name, e.case_id) for e in entries] == \
        [("Koffi, Joseph", None), ("Koffi", None)]


def test_load_names_txt_dedupe_and_comments(tmp_path):
    f = tmp_path / "names.txt"
    f.write_text("# batch 1\nKoffi\n  koffi  \nTrammell, Dwayne Jr\n", encoding="utf-8")
    entries = load_names(f)
    assert [e.name for e in entries] == ["Koffi", "Trammell, Dwayne Jr"]


def test_load_names_rejects_junk(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        load_names(empty)
    short = tmp_path / "short.txt"
    short.write_text("K\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_names(short)


def test_names_from_list_caps_and_dedupes():
    entries = names_from_list(["Koffi", "koffi", "  Trammell  "])
    assert [e.name for e in entries] == ["Koffi", "Trammell"]
    with pytest.raises(ValueError):
        names_from_list([str(i) for i in range(1, 205)])  # > default max 200


# --- outputs ---------------------------------------------------------------------

def _records_outcomes():
    rec = ParcelRecord(
        parcel_id="147.3.2.059.0000",
        owners=["KOUMEDI ABLA DELALI", "AMEDAYENOU GALLEY KOFFI"],
        property_address="197 HIGH POINT WAY", city="HIRAM", state="GA",
        zip_code="30141", subdivision="HIGHLAND FALLS PHS 5",
        matched_names=["Koffi"], notes=["note one"], source_url="https://x/y",
    )
    oc = NameOutcome(name="Koffi", case_id="c1", status="ok",
                     candidates=["Koffi"], parcel_ids=[rec.parcel_id],
                     per_candidate={"Koffi": 1}, seconds=2.5)
    return [rec], [oc]


def test_store_outputs(tmp_path):
    recs, ocs = _records_outcomes()
    files = store.write_outputs(
        tmp_path, recs, ocs, store.Config(), label="t",
        summary={"parcels": 1, "names_total": 1, "ok": 1, "cached": 0,
                 "zero": 0, "failed": 0, "seconds": 2.5, "resumed": False})
    assert all(f.exists() for f in files)
    csv_text = files[0].read_text(encoding="utf-8-sig")
    header = csv_text.splitlines()[0]
    assert header.split(",") == [
        "Queried Name(s)", "Owner(s) as recorded", "Property Address", "City",
        "State", "Zip Code", "Subdivision", "Notes", "Source URL",
    ]
    assert "147.3.2.059.0000" not in csv_text and "c1" not in csv_text
    assert "30141" in csv_text
    md = files[1].read_text(encoding="utf-8")
    assert "| [c1](#) |" not in md  # sanity: no accidental markdown links
    assert "147.3.2.059.0000" not in md and "Case ID" not in md
    assert "HIGHLAND FALLS PHS 5" in md and "note one" in md
    log = files[2].read_text(encoding="utf-8")
    assert "Status: ok" in log and "Koffi" in log
    assert "147.3.2.059.0000" not in log


def test_cache_roundtrip(tmp_path):
    cfg = store.Config()
    cfg.data_dir = str(tmp_path)
    recs, _ = _records_outcomes()
    store.cache_put(cfg, "Koffi", [recs[0].parcel_id],
                    [r.to_dict() for r in recs], {"Koffi": 1}, ["Koffi"])
    hit = store.cache_get(cfg, "Koffi")
    assert hit and hit["parcel_ids"] == [recs[0].parcel_id]
    assert hit["records"][0]["city"] == "HIRAM"
    cfg.cache_ttl_hours = 0
    assert store.cache_get(cfg, "Koffi") is None  # expired
