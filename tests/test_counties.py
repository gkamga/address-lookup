"""Unit tests for the multi-county layer: registry, URL derivation, config
resolution, and per-county cache isolation."""
from __future__ import annotations

import json

import pytest

from lookup.config import Config
from lookup.counties import (BUILTIN_REGISTRY, apply_county, county_from_url,
                             derive_key_from_url, display_name_from_key,
                             get_county, load_registry, user_registry_path)
from lookup.store import cache_path


def test_builtin_registry_loads_public_qpublic_sources(tmp_path):
    reg = load_registry(tmp_path)
    assert len(reg) == 153
    assert {"paulding-ga", "jackson-ga", "walker-ga"} <= set(reg)
    assert {"bacon-ga", "coweta-ga", "jeff-davis-ga", "appling-ga",
            "wilkinson-ga", "baker-ga", "tattnall-ga", "upson-ga",
            "wilcox-ga"} <= set(reg)
    for c in reg.values():
        assert c.key and c.name and c.search_url.startswith("http")
    assert "App=PauldingCountyGA" in reg["paulding-ga"].search_url
    assert "App=JacksonCountyGA" in reg["jackson-ga"].search_url
    assert "App=WalkerCountyGA" in reg["walker-ga"].search_url
    assert "App=CowetaCountyGA" in reg["coweta-ga"].search_url
    assert "App=JeffdavisCountyGA" in reg["jeff-davis-ga"].search_url
    assert "AppID=713" in reg["baker-ga"].search_url
    sources = json.loads(BUILTIN_REGISTRY.with_name("georgia_sources.json").read_text())
    assert len(sources["counties"]) == 159
    public_qpublic = {key for key, row in sources["counties"].items()
                      if row["platform"] == "qpublic_or_beacon"
                      and row["owner_search_access"] == "public"}
    assert set(reg) == public_qpublic
    assert {"cobb-ga", "fulton-ga", "gwinnett-ga"} <= set(reg)
    assert "dekalb-ga" not in reg
    assert reg["cobb-ga"].verification_status == "needs_review"
    assert reg["fulton-ga"].verification_status == "passed"
    assert sources["counties"]["fulton-ga"]["verification"]["issues"] == []
    counts = sources["summary"]["verification_status_counts"]
    assert counts["passed"] == 136 and counts["needs_review"] == 17


def test_user_registry_overrides_builtin(tmp_path):
    (tmp_path / "counties.json").write_text(json.dumps({
        "paulding-ga": {"name": "My Renamed County",
                        "search_url": "https://example.com/App=PauldingCountyGA"}
    }), encoding="utf-8")
    reg = load_registry(tmp_path)
    assert reg["paulding-ga"].name == "My Renamed County"
    assert reg["paulding-ga"].search_url == "https://example.com/App=PauldingCountyGA"
    # other entries untouched
    assert "App=JacksonCountyGA" in reg["jackson-ga"].search_url


def test_user_registry_requires_search_url(tmp_path):
    (tmp_path / "counties.json").write_text(json.dumps({"bad": {"name": "x"}}),
                                            encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(tmp_path)


def test_derive_key_from_url_variants():
    assert derive_key_from_url(
        "https://qpublic.schneidercorp.com/Application.aspx"
        "?App=FloydCountyGA&Layer=Parcels&PageType=Search") == "floyd-county-ga"
    assert derive_key_from_url(
        "https://qpublic.schneidercorp.com/Application.aspx?AppID=1086") == "app-1086"
    assert "some-host" in derive_key_from_url("https://some-host.example/xyz?a=1")


def test_display_name_from_key():
    assert display_name_from_key("floyd-county-ga") == "Floyd County GA"
    assert display_name_from_key("app-1086") == "App 1086"


def test_county_from_url_ad_hoc():
    c = county_from_url("https://qpublic.schneidercorp.com/Application.aspx"
                        "?App=CowetaCountyGA&Layer=Parcels&PageType=Search")
    assert c.key == "coweta-county-ga"
    assert c.name == "Coweta County GA"
    assert c.source == "ad-hoc URL"


def test_apply_county_stamps_config():
    cfg = Config()
    county = county_from_url("https://qpublic.schneidercorp.com/Application.aspx"
                             "?App=CowetaCountyGA&Layer=Parcels&PageType=Search")
    apply_county(cfg, county)
    assert cfg.county_key == "coweta-county-ga"
    assert cfg.county_name == "Coweta County GA"
    assert "App=CowetaCountyGA" in cfg.search_url


def test_get_county_unknown_returns_none():
    assert get_county("does-not-exist", data_dir="nonexistent-dir") is None


def test_cache_keys_are_county_isolated():
    cfg_a, cfg_b = Config(), Config()
    cfg_b.county_key = "jackson-ga"
    assert cache_path(cfg_a, "Koffi") != cache_path(cfg_b, "Koffi")
    # same county, same name -> same path (dedup by design)
    assert cache_path(cfg_a, "Koffi") == cache_path(Config(), "Koffi")
    assert user_registry_path("data").name == "counties.json"
