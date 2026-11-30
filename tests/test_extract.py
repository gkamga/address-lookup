"""Unit tests for the extraction rules (pure functions, fixture-based)."""
from __future__ import annotations

from pathlib import Path

import pytest

from lookup.extract import NOT_SHOWN, build_record, parse_detail

FIXTURE = Path(__file__).resolve().parent.parent / "lookup" / "fixtures" / "detail_sample.txt"
FIXTURE_WALKER = Path(__file__).resolve().parent.parent / "lookup" / "fixtures" / "detail_walker.txt"
FIXTURE_OWNER_LABELS = (
    Path(__file__).resolve().parent.parent / "lookup" / "fixtures"
    / "detail_owner_labels_spaced_postal.txt"
)


@pytest.fixture(scope="module")
def fixture_record():
    parsed = parse_detail(FIXTURE.read_text(encoding="utf-8"))
    return build_record(parsed, parcel_id="147.3.2.059.0000")


def test_fixture_ground_truth(fixture_record):
    rec = fixture_record
    assert rec.parcel_id == "147.3.2.059.0000"
    assert rec.owners == ["KOUMEDI ABLA DELALI", "AMEDAYENOU GALLEY KOFFI"]
    assert rec.property_address == "197 HIGH POINT WAY"
    assert rec.city == "HIRAM"
    assert rec.state == "GA"
    assert rec.zip_code == "30141"
    assert rec.subdivision == "HIGHLAND FALLS PHS 5"
    assert rec.notes == []  # mailing == location, zips agree


def test_missing_subdivision_becomes_not_shown():
    text = (
        " Owner\nJANE Q PUBLIC\n 123 MAIN ST\nDALLAS, GA 30132\n"
        " Summary\nParcel Number\n111.2.2.001.0000\nLocation Address\n123 MAIN ST\n"
        "Zip Code\n30132\nSubdivision\nLot #\n7\nUntitled Section\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.subdivision == NOT_SHOWN
    assert rec.owners == ["JANE Q PUBLIC"]
    assert rec.city == "DALLAS" and rec.state == "GA" and rec.zip_code == "30132"


def test_zip_mismatch_is_flagged_not_invented():
    text = (
        " Owner\nJ SMITH\n 9 OAK AVE\nACWORTH, GA 30123\n"
        " Summary\nParcel Number\n222.0.0.002.0000\nLocation Address\n9 OAK AVE\n"
        "Zip Code\n30101\nSubdivision\nSOME ACRES\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.zip_code == "30101"  # Summary value is primary
    assert any("differs from the mailing line (30123)" in n for n in rec.notes)


def test_mailing_differs_from_location_is_flagged():
    text = (
        " Owner\nJ SMITH\n PO BOX 88\nMARIETTA, GA 30060\n"
        " Summary\nParcel Number\n333.0.0.003.0000\nLocation Address\n9 OAK AVE\n"
        "Zip Code\n30101\nSubdivision\nSOME ACRES\n"
    )
    rec = build_record(parse_detail(text))
    assert any("mailing address differs" in n for n in rec.notes)
    assert rec.city == "MARIETTA"  # from the mailing line, as recorded


def test_no_city_line_falls_back_to_grid_owner():
    text = (
        " Summary\nParcel Number\n444.0.0.004.0000\nLocation Address\n1 ELM ST\n"
        "Zip Code\n30132\n"
    )
    rec = build_record(parse_detail(text), grid_owner="SMITH FAMILY TRUST")
    assert rec.owners == ["SMITH FAMILY TRUST"]
    assert rec.city == NOT_SHOWN and rec.state == NOT_SHOWN
    assert any("city/state not found" in n for n in rec.notes)


def test_zip4_extension_and_multi_owner():
    text = (
        " Owner\nA ONE\nB TWO\n 5 PINE RD\nHIRAM, GA 30141-1234\n"
        " Summary\nParcel Number\n555.0.0.005.0000\nLocation Address\n5 PINE RD\n"
        "Zip Code\n30141\nSubdivision\nPINE ESTATES PH 2\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.owners == ["A ONE", "B TWO"]
    assert rec.city == "HIRAM" and rec.state == "GA"
    assert rec.zip_code == "30141"  # Summary value stays primary
    assert any("30141-1234" in n for n in rec.notes)  # zip4 on mailing line flagged


def test_walker_layout_owner_card_after_summary():
    """Walker County (live-verified 2026-11-29): Owner card comes AFTER the
    Summary, mailing address differs from location, no subdivision field."""
    rec = build_record(parse_detail(FIXTURE_WALKER.read_text(encoding="utf-8")),
                       parcel_id="0006 017A")
    assert rec.owners == ["SMITH CARLOS C"]
    assert rec.property_address == "1025 MOUNT OLIVE RD"
    assert rec.city == "LOOKOUT MOUNTAIN" and rec.state == "GA"
    assert rec.zip_code == "30750"
    assert rec.subdivision == NOT_SHOWN
    assert any("mailing address differs" in n for n in rec.notes)
    assert not any("not found" in n or "missing" in n for n in rec.notes)


def test_owner_labels_and_unpunctuated_spaced_zip4_after_summary():
    """Generic layout with a duplicated current-owner label and ZIP+4 space."""
    rec = build_record(parse_detail(FIXTURE_OWNER_LABELS.read_text(encoding="utf-8")))
    assert rec.owners == ["EXAMPLE HOLDINGS LLC"]
    assert rec.property_address == "42 EXAMPLE ST SE ATLANTA"
    assert rec.city == "ATLANTA" and rec.state == "GA"
    assert rec.zip_code == "30315-1512"
    assert rec.subdivision == NOT_SHOWN
    assert any("Zip taken from the mailing line" in n for n in rec.notes)
    assert not any("mailing address differs" in n for n in rec.notes)


def test_unpunctuated_multiword_city_without_zip4():
    text = (
        " Summary\nParcel Number\n999.0.0.009.0000\n"
        "Location Address\n10 MAIN ST UNION CITY\nView Map\n"
        "Owner\nEXAMPLE OWNER\n10 MAIN ST\nUNION CITY GA 30291\nLand\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.owners == ["EXAMPLE OWNER"]
    assert rec.city == "UNION CITY" and rec.state == "GA"
    assert rec.zip_code == "30291"
    assert not any("mailing address differs" in n for n in rec.notes)


def test_owner_card_with_different_mailing_city_is_flagged():
    text = (
        " Summary\nParcel Number\n998.0.0.008.0000\n"
        "Location Address\n2435 SAMPLE AVE SOUTH FULTON\nView Map\n"
        "Owner\nEXAMPLE OWNER\n2435 SAMPLE AVE\nRIVERDALE GA 30296\nLand\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.owners == ["EXAMPLE OWNER"]
    assert rec.city == "RIVERDALE" and rec.zip_code == "30296"
    assert any("mailing address differs" in n for n in rec.notes)


def test_unbounded_owner_card_uses_grid_owner_without_copying_page_text():
    text = (
        " Summary\nParcel Number\n997.0.0.007.0000\n"
        "Location Address\n500 UNMATCHED RD\nView Map\n"
        "Owner\nEXAMPLE OWNER\nMost Current Owner\nEXAMPLE OWNER\n"
        "Owner Info Last Updated 1/1/2026\nLand\n"
    )
    rec = build_record(parse_detail(text), grid_owner="EXAMPLE OWNER FROM GRID")
    assert rec.owners == ["EXAMPLE OWNER FROM GRID"]
    assert all("Most Current Owner" not in owner for owner in rec.owners)
    assert any("boundary could not be determined" in n for n in rec.notes)


def test_owner_card_without_locality_uses_matching_location_line():
    text = (
        " Owner\nEXAMPLE FAMILY LLC\n10 MAIN ST\n Summary\n"
        "Parcel Number\n996.0.0.006.0000\nLocation Address\n10 MAIN ST\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.owners == ["EXAMPLE FAMILY LLC"]
    assert rec.property_address == "10 MAIN ST"
    assert rec.city == NOT_SHOWN and rec.state == NOT_SHOWN
    assert any("no recognized city/state/ZIP" in n for n in rec.notes)


def test_owner_card_after_summary_synthetic():
    text = (
        " Summary\nParcel Number\n777.0.0.007.0000\nLocation Address\n1 OAK ST\n"
        "Zip Code\n30123\nView Map\nOwner\nMARY REYES\n1 OAK ST\nDALLAS, GA 30123\n"
        " Land\nType\nDescription\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.owners == ["MARY REYES"]
    assert rec.city == "DALLAS" and rec.state == "GA" and rec.zip_code == "30123"
    assert rec.subdivision == NOT_SHOWN
    assert rec.notes == []


def test_property_address_label_alias():
    text = (
        " Owner\nJ DOE\n 1 OAK ST\nDALLAS, GA 30123\n"
        " Summary\nParcel ID\n888.0.0.008.0000\nProperty Address\n1 OAK ST\n"
        "Zip Code\n30123\n"
    )
    rec = build_record(parse_detail(text))
    assert rec.property_address == "1 OAK ST"
    assert rec.parcel_id == "888.0.0.008.0000"


def test_no_summary_section_does_not_crash():
    rec = build_record(parse_detail("something unexpected"))
    assert rec.property_address == NOT_SHOWN
    assert any("Summary section not found" in n for n in rec.notes)
