"""Runtime configuration, driven by LOOKUP_* environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(v: str | None, default: bool) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Config:
    # County identity (defaults = first built-in registry entry)
    county_key: str = "paulding-ga"
    county_name: str = "Paulding County, GA"
    sample_name: str = "Koffi"           # probe default search name
    # Control-ID overrides for non-standard qPublic templates (rare)
    name_input_id: str = ""
    search_target: str = ""
    grid_id: str = ""
    # Target site (Paulding County GA owner/parcels layer by default;
    # set LOOKUP_COUNTY or pass --county/--url to point at another county)
    search_url: str = (
        "https://qpublic.schneidercorp.com/Application.aspx"
        "?App=PauldingCountyGA&Layer=Parcels&PageType=Search"
    )
    # Politeness / rate limits (seconds)
    name_delay: float = 3.5      # sleep between input names
    page_delay: float = 1.2      # sleep between candidate searches / grid pages
    detail_delay: float = 0.8    # sleep between parcel detail fetches
    # Limits
    max_names: int = 200
    max_parcels_per_name: int = 50
    max_pages_per_search: int = 25
    # Variant discovery via the page's own typeahead API (best effort)
    variants: bool = True
    typeahead_max: int = 8
    # Result cache (per queried name) to avoid re-hitting the site
    cache_ttl_hours: int = 72
    # Resilience
    request_retries: int = 2
    challenge_timeout_s: int = 120
    # Browser
    headless: bool = False            # must stay False under Xvfb for Turnstile
    viewport_w: int = 1280
    viewport_h: int = 800
    # Server
    host: str = "127.0.0.1"
    port: int = 8000
    # Directories (container defaults set via env in Dockerfile)
    out_dir: str = "out"
    data_dir: str = "data"
    # Web app: local owner by default; public sharing requires verified Access JWTs.
    auth_mode: str = "local"
    cf_team_domain: str = ""
    cf_audience: str = ""
    allowed_emails: str = ""
    public_hostname: str = ""
    web_port: int = 8080
    upload_max_bytes: int = 1024 * 1024
    queued_jobs_per_user: int = 3
    request_timeout_s: int = 45


def load_config() -> Config:
    env = os.environ.get
    cfg = Config(
        search_url=env("LOOKUP_SEARCH_URL", Config.search_url),
        name_delay=float(env("LOOKUP_NAME_DELAY", Config.name_delay)),
        page_delay=float(env("LOOKUP_PAGE_DELAY", Config.page_delay)),
        detail_delay=float(env("LOOKUP_DETAIL_DELAY", Config.detail_delay)),
        max_names=int(env("LOOKUP_MAX_NAMES", Config.max_names)),
        max_parcels_per_name=int(env("LOOKUP_MAX_PARCELS_PER_NAME",
                                     Config.max_parcels_per_name)),
        max_pages_per_search=int(env("LOOKUP_MAX_PAGES_PER_SEARCH",
                                     Config.max_pages_per_search)),
        variants=_bool(env("LOOKUP_VARIANTS"), Config.variants),
        typeahead_max=int(env("LOOKUP_TYPEAHEAD_MAX", Config.typeahead_max)),
        cache_ttl_hours=int(env("LOOKUP_CACHE_TTL_HOURS", Config.cache_ttl_hours)),
        request_retries=int(env("LOOKUP_REQUEST_RETRIES", Config.request_retries)),
        challenge_timeout_s=int(env("LOOKUP_CHALLENGE_TIMEOUT_S",
                                    Config.challenge_timeout_s)),
        headless=_bool(env("LOOKUP_HEADLESS"), Config.headless),
        viewport_w=int(env("LOOKUP_VIEWPORT_W", Config.viewport_w)),
        viewport_h=int(env("LOOKUP_VIEWPORT_H", Config.viewport_h)),
        host=env("LOOKUP_HOST", Config.host),
        port=int(env("LOOKUP_PORT", Config.port)),
        out_dir=env("LOOKUP_OUT_DIR", Config.out_dir),
        data_dir=env("LOOKUP_DATA_DIR", Config.data_dir),
        auth_mode=env("LOOKUP_AUTH_MODE", Config.auth_mode),
        cf_team_domain=env("LOOKUP_CF_TEAM_DOMAIN", ""),
        cf_audience=env("LOOKUP_CF_AUDIENCE", ""),
        allowed_emails=env("LOOKUP_ALLOWED_EMAILS", ""),
        public_hostname=env("LOOKUP_PUBLIC_HOSTNAME", ""),
        web_port=int(env("LOOKUP_WEB_PORT", Config.web_port)),
        upload_max_bytes=int(env("LOOKUP_UPLOAD_MAX_BYTES", Config.upload_max_bytes)),
        queued_jobs_per_user=int(env("LOOKUP_QUEUED_JOBS_PER_USER", Config.queued_jobs_per_user)),
        request_timeout_s=int(env("LOOKUP_REQUEST_TIMEOUT_S", Config.request_timeout_s)),
    )
    # County resolution: LOOKUP_COUNTY env (an explicit LOOKUP_SEARCH_URL wins).
    county_key = env("LOOKUP_COUNTY", "")
    if county_key:
        from .counties import apply_county, get_county

        county = get_county(county_key, cfg.data_dir)
        if county is None:
            raise ValueError(
                f"unknown county {county_key!r} — run `python -m lookup counties` "
                f"to list registered counties, or add it to "
                f"{cfg.data_dir}/counties.json")
        apply_county(cfg, county)
        if env("LOOKUP_SEARCH_URL"):  # explicit URL override wins
            cfg.search_url = env("LOOKUP_SEARCH_URL")
    return cfg
