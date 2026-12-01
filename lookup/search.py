"""Search layer: control discovery, typeahead variants, postback search,
grid parsing, detail fetch. County-agnostic: the owner-name input, search
trigger and results grid are DISCOVERED on the live page (qPublic template)
with config overrides as escape hatch (cfg.name_input_id / search_target /
grid_id for non-standard counties -- `probe --save` writes them).

All HTTP happens INSIDE the verified browser page via same-origin fetch()
(Cloudflare challenges fire on navigations only -- the proven pilot approach).
The ASP.NET WebForms search is replayed as a form POST with fresh __VIEWSTATE
every time; the results grid is parsed with DOMParser in-page.
"""
from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, quote, urlsplit

from .config import Config
from .models import GridParcel
from .validation import ExtractionError, parcel_key

# qPublic-standard control IDs (verified on Paulding; the template is shared
# by ~140 GA counties). Discovery overrides these per county.
DEFAULT_NAME_INPUT_ID = "ctlBodyPane_ctl00_ctl01_txtName"
DEFAULT_SEARCH_TARGET = "ctlBodyPane$ctl00$ctl01$btnSearch"
DEFAULT_GRID_SEL = "[id*='gvwParcelResults'], [id*='gvwResults']"

# --- in-page JavaScript (executed via session.eval) -------------------------

DISCOVER_CONTROLS_JS = r"""
() => {
  const form = document.forms[0];
  if (!form) return {form_found: false};
  const out = {form_found: true, name_input: null, search: null, grid: null};
  const inputs = Array.from(form.querySelectorAll('input[type="text"], input:not([type])'));
  const nameInput = inputs.find(i => /txtname/i.test(i.id))
                 || inputs.find(i => /name/i.test(i.id)) || inputs[0];
  if (nameInput) out.name_input = {id: nameInput.id, name: nameInput.name};
  const prefix = nameInput && nameInput.name
    ? nameInput.name.replace(/\$[^$]+$/, '') : '';
  const submit = Array.from(form.querySelectorAll('input[type="submit"], button[type="submit"]'))
    .find(b => (prefix && (b.name || '').startsWith(prefix + '$')
              && /search/i.test((b.name || '') + ' ' + (b.id || '') + ' ' + (b.value || '')))
          || /search/i.test(b.id) || /search/i.test(b.value || ''));
  if (submit) out.search = {kind: 'submit', name: submit.name, value: submit.value};
  if (!out.search) {
    const links = Array.from(form.querySelectorAll('a')).map(a => {
      const m = /__doPostBack\('([^']*)'\s*,\s*'([^']*)'/.exec(a.getAttribute('href') || '');
      return m ? {kind: 'link', target: m[1], argument: m[2]} : null;
    }).filter(t => t && /search/i.test(t.target));
    const link = (prefix && links.find(t => t.target.startsWith(prefix + '$')))
              || links[0];
    if (link) out.search = link;
  }
  const grid = document.querySelector("[id*='gvwParcelResults'], [id*='gvwResults']");
  out.grid = grid ? grid.id : null;
  return out;
}
"""

SEARCH_POSTBACK_JS = r"""
async (p) => {
  const form = document.forms[0];
  if (!form) throw new Error('no form found');
  const fd = new FormData();
  // Each new owner query starts from the search form. A no-results/report
  // response has different WebForms state and cannot submit another search.
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    if (['checkbox', 'radio'].includes(el.type) && !el.checked) continue;
    if (['submit', 'image', 'button'].includes(el.type)) continue;  // set explicitly below
    fd.append(el.name, el.value);
  }
  const inp = document.getElementById(p.name_input_id);
  if (!inp) throw new Error('owner-name input not found: ' + p.name_input_id);
  fd.set(inp.name || p.name_input_id, p.name_value);
  if (p.submit_name) fd.set(p.submit_name, p.submit_value || 'Search');
  fd.set('__EVENTTARGET', p.event_target || '');
  fd.set('__EVENTARGUMENT', p.event_argument || '');
  const r = await fetch(window.location.href, {method: 'POST', body: fd, credentials: 'same-origin', signal: AbortSignal.timeout(p.timeout_ms || 45000)});
  if (!r.ok) throw new Error('search HTTP ' + r.status);
  const html = await r.text();
  const responseForm = new DOMParser().parseFromString(html, 'text/html').forms[0];
  if (responseForm) window.__lookupFormValues = Array.from(responseForm.elements)
    .filter(el => el.name && !el.disabled && !['submit', 'image', 'button'].includes(el.type)
      && (!['checkbox', 'radio'].includes(el.type) || el.checked))
    .map(el => [el.name, el.value]);
  return html;
}
"""

POSTBACK_GENERIC_JS = r"""
async (payload) => {
  const form = document.forms[0];
  if (!form) throw new Error('no form found');
  const fd = new FormData();
  if (window.__lookupFormValues) {
    for (const [name, value] of window.__lookupFormValues) fd.append(name, value);
  } else for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    if (['checkbox', 'radio'].includes(el.type) && !el.checked) continue;
    if (['submit', 'image', 'button'].includes(el.type)) continue;
    fd.append(el.name, el.value);
  }
  fd.set('__EVENTTARGET', payload.target || '');
  fd.set('__EVENTARGUMENT', payload.argument || '');
  const r = await fetch(window.location.href, {method: 'POST', body: fd, credentials: 'same-origin', signal: AbortSignal.timeout(payload.timeout_ms || 45000)});
  if (!r.ok) throw new Error('pagination HTTP ' + r.status);
  const html = await r.text();
  const responseForm = new DOMParser().parseFromString(html, 'text/html').forms[0];
  if (responseForm) window.__lookupFormValues = Array.from(responseForm.elements)
    .filter(el => el.name && !el.disabled && !['submit', 'image', 'button'].includes(el.type)
      && (!['checkbox', 'radio'].includes(el.type) || el.checked))
    .map(el => [el.name, el.value]);
  return html;
}
"""

PARSE_GRID_JS = r"""
(p) => {
  const html = p.html;
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const grid = doc.querySelector(p.gridSel || "[id*='gvwParcelResults'], [id*='gvwResults']");
  const out = {rows: [], links: [], pagers: [], zero: false};
  // The navigation always contains "No Global Search Results Return".
  // That message says nothing about the owner search we just submitted.
  const resultText = (grid || doc.querySelector('#ctlBodyPane') || doc.body).textContent || '';
  out.zero = /\bNo\s+(?:(?:matching|search)\s+)?(?:results|records|parcels)\s+(?:(?:were\s+)?(?:found|returned|to\s+display)|match\s+your\s+search\s+criteria)\b/i.test(resultText);
  if (!grid) {
    // A unique owner match can redirect straight to a report instead of a grid.
    const action = doc.forms[0]?.getAttribute('action');
    if (action) {
      const url = new URL(action, window.location.href);
      const query = url.searchParams;
      if (url.origin === window.location.origin && query.get('PageTypeID') === '4'
          && query.get('KeyValue')) {
        out.detail = {href: url.href, parcel_id: query.get('KeyValue')};
      }
    }
    return out;
  }
  grid.querySelectorAll('tr').forEach(tr => {
    const cells = Array.from(tr.querySelectorAll('td, th')).map(
      c => (c.textContent || '').trim().replace(/\s+/g, ' '));
    const header = cells.some(c => /^(parcel\s*(id|number))$/i.test(c));
    if (header || tr.querySelector("a[href*='PageTypeID=4']")) out.rows.push(cells);
  });
  grid.querySelectorAll("a[href*='PageTypeID=4']").forEach(a => {
    out.links.push({label: (a.innerText || '').trim(), href: a.getAttribute('href')});
  });
  grid.querySelectorAll("a[href*='__doPostBack']").forEach(a => {
    const m = /__doPostBack\('([^']*)'\s*,\s*'([^']*)'\)/.exec(a.getAttribute('href') || '');
    const label = (a.innerText || '').trim();
    if (m && (/^\d+$/.test(label) || /next|>>|\.\.\./i.test(label))) {
      out.pagers.push({target: m[1], argument: m[2], label: label});
    }
  });
  return out;
}
"""

FETCH_DETAIL_JS = r"""
async (payload) => {
  const r = await fetch(payload.url, {credentials: 'same-origin', signal: AbortSignal.timeout(payload.timeout_ms || 45000)});
  const html = await r.text();
  const doc = new DOMParser().parseFromString(html, 'text/html');
  doc.querySelectorAll('script,style').forEach(s => s.remove());
  // DOMParser documents are not rendered; innerText falls back to textContent
  // and otherwise loses BR separators inside addresses and owner cards.
  doc.querySelectorAll('br').forEach(br => br.replaceWith(doc.createTextNode('\n')));
  const body = doc.body ? doc.body.innerText : (doc.documentElement.textContent || '');
  const txt = body.replace(/[ \t]+/g, ' ').replace(/\n{2,}/g, '\n').replace(/\n\s*\n/g, '\n');
  return {html: html, text: txt, status: r.status};
}
"""

FETCH_JSON_JS = r"""
async (url) => {
  const r = await fetch(url, {credentials: 'same-origin', signal: AbortSignal.timeout(45000)});
  return await r.json();
}
"""

FIND_QPS_JS = r"""
() => {
  const m = /QPS=([A-Za-z0-9_\-]+)/.exec(document.documentElement.innerHTML);
  return m ? m[1] : null;
}
"""

# --- python-side helpers -----------------------------------------------------

GRID_COL_KEYS = {          # squashed header text -> GridParcel field
    "parcelid": "parcel_id",
    "parcelnumber": "parcel_id",
    "owner": "owner",
    "ownername": "owner",
    "propertyaddress": "address",
    "locationaddress": "address",
    "subdivision": "subdivision",
    "subdivisionname": "subdivision",
}
# Fallback column positions when no header row is present. Verified against
# the live grid (2026-11-28, td+th collected): blank, Parcel ID, Account,
# Owner, Address, Acres, Lot, Subdivision, Map, B_RawParcelID.
_FALLBACK_COLS = {"parcel_id": 1, "owner": 3, "address": 4, "subdivision": 7}


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def looks_like_challenge(html: str | None) -> bool:
    if not html:
        return True
    low = html[:4000].lower()
    return "just a moment" in low or "cf-chl" in low or "challenge-platform" in low


def discover_controls(session, cfg: Config) -> dict:
    """Find the county page's owner-name input, search trigger, results grid.

    Precedence: explicit cfg override > live discovery > qPublic defaults.
    """
    raw = {}
    try:
        raw = session.eval(DISCOVER_CONTROLS_JS) or {}
    except Exception:
        pass
    name_input_id = (cfg.name_input_id
                     or (raw.get("name_input") or {}).get("id")
                     or DEFAULT_NAME_INPUT_ID)
    if cfg.search_target:
        search = {"kind": "link", "target": cfg.search_target, "argument": ""}
    else:
        search = (raw.get("search")
                  or {"kind": "link", "target": DEFAULT_SEARCH_TARGET,
                      "argument": ""})
    grid_sel = f"[id*='{cfg.grid_id}']" if cfg.grid_id else None
    return {"name_input_id": name_input_id, "search": search,
            "grid_sel": grid_sel, "raw": raw}


def default_controls(cfg: Config) -> dict:
    """No-browser controls (offline paths: dry-run, tests)."""
    return {
        "name_input_id": cfg.name_input_id or DEFAULT_NAME_INPUT_ID,
        "search": ({"kind": "link", "target": cfg.search_target,
                    "argument": ""} if cfg.search_target else
                   {"kind": "link", "target": DEFAULT_SEARCH_TARGET,
                    "argument": ""}),
        "grid_sel": f"[id*='{cfg.grid_id}']" if cfg.grid_id else None,
        "raw": {},
    }


def parse_grid_result(parsed: dict) -> list[GridParcel]:
    """Turn the in-page grid parse into GridParcel objects (header-aware)."""
    rows = parsed.get("rows") or []
    links = parsed.get("links") or []
    header_i, colmap = None, {}
    for i, cells in enumerate(rows):
        sq = [_squash(c) for c in cells]
        if "parcelid" in sq or "parcelnumber" in sq:
            header_i = i
            colmap = {field: sq.index(key) for key, field in GRID_COL_KEYS.items()
                      if key in sq}
            break
    data_rows = rows[header_i + 1:] if header_i is not None else rows

    parcels: list[GridParcel] = []
    seen: set[str] = set()
    for cells in data_rows:
        def cell(field: str, fallback: int) -> str:
            # A recognized header is authoritative: an omitted optional column
            # cannot borrow a positional value such as Map or B_RawParcelID.
            if header_i is not None and field not in colmap:
                return ""
            idx = colmap.get(field, fallback)
            return cells[idx].strip() if idx < len(cells) else ""
        pid = cell("parcel_id", _FALLBACK_COLS["parcel_id"])
        if not pid or pid in seen:
            continue
        seen.add(pid)
        # Parcel IDs can be space-padded ("0006     017A"): grid text collapses
        # runs of spaces, hrefs carry them as '+' ("KeyValue=0006+++++017A").
        # Compare with all whitespace/+ removed so both forms match.
        pid_key = parcel_key(pid)
        href = ""
        for lk in links:
            h = lk.get("href") or ""
            key_value = parse_qs(urlsplit(h).query).get("KeyValue", [""])[0]
            if parcel_key(key_value) == pid_key or \
                    parcel_key(lk.get("label", "")) == pid_key:
                href = h
                break
        parcels.append(GridParcel(
            parcel_id=pid,
            owner=cell("owner", _FALLBACK_COLS["owner"]),
            address=cell("address", _FALLBACK_COLS["address"]),
            subdivision=cell("subdivision", _FALLBACK_COLS["subdivision"]),
            detail_href=href,
        ))
    return parcels


def _validated_grid(parsed: dict) -> list[GridParcel]:
    parcels = parse_grid_result(parsed)
    if not parcels:
        if not parsed.get("zero"):
            raise ExtractionError("owner search returned neither parcel rows nor an explicit "
                                  "no-results message; response layout may have changed")
        return []
    headers = [{_squash(cell) for cell in row} for row in parsed.get("rows", [])]
    if not any(({"parcelid", "parcelnumber"} & row)
               and ({"owner", "ownername"} & row) for row in headers):
        raise ExtractionError("owner search grid headers were not recognized")
    for parcel in parcels:
        if not parcel.owner or not parcel.detail_href:
            raise ExtractionError(f"parcel {parcel.parcel_id}: owner or detail link missing "
                                  "from search grid")
    return parcels


def _base_url(search_url: str) -> str:
    parts = urlsplit(search_url)
    return f"{parts.scheme}://{parts.netloc}"


def typeahead_variants(session, cand: str, cfg: Config) -> list[str]:
    """Best-effort: how the county itself records names close to `cand`.

    Uses the page's own autocomplete API. Requires a QPS token in the page;
    returns [] when it cannot be found (the plain search still works).
    """
    try:
        token = session.eval(FIND_QPS_JS)
        if not token:
            return []
        url = (f"{_base_url(cfg.search_url)}/api/UpmTypeahead/Name"
               f"?QPS={token}&text={quote(cand)}&sourceId=undefined&archiveTag=")
        data = session.eval(FETCH_JSON_JS, url)
        names = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict):
                n = (item.get("OwnerName") or "").strip()
                if n and n.lower() != cand.lower() and n not in names:
                    names.append(n)
        return names[: cfg.typeahead_max]
    except Exception:
        return []


def _postback_with_retry(session, js, arg, cfg):
    html = session.eval(js, arg)
    for _ in range(cfg.request_retries):
        if not looks_like_challenge(html):
            return html
        session.ensure_ready()
        html = session.eval(js, arg)
    if looks_like_challenge(html):
        raise RuntimeError("search response is a Cloudflare challenge page "
                           "(session clearance failed)")
    return html


def _search_payload(controls: dict, cand: str) -> dict:
    """Build the POST payload for the discovered search trigger."""
    s = controls["search"]
    p = {"name_input_id": controls["name_input_id"], "name_value": cand,
         "event_target": "", "event_argument": "",
         "submit_name": "", "submit_value": ""}
    if s.get("kind") == "submit":
        p["submit_name"] = s.get("name") or ""
        p["submit_value"] = s.get("value") or "Search"
    else:
        p["event_target"] = s.get("target") or ""
        p["event_argument"] = s.get("argument") or ""
    return p


def _next_pager(parsed: dict, page_number: int, visited: set) -> dict | None:
    available = [pager for pager in parsed.get("pagers", [])
                 if (pager["target"], pager["argument"], pager["label"]) not in visited]
    forward = [pager for pager in available
               if pager["label"].isdigit() and int(pager["label"]) > page_number]
    if forward:
        return min(forward, key=lambda pager: int(pager["label"]))
    return next((pager for pager in available
                 if re.search(r"next|>>|\.\.\.", pager["label"], re.I)), None)


def search_candidates(session, cand: str, cfg: Config,
                      controls: dict | None = None) -> tuple[list[GridParcel], int]:
    """Run one owner search (incl. pagination). Returns (parcels, pages)."""
    controls = controls or default_controls(cfg)
    grid_arg = lambda html: {"html": html, "gridSel": controls.get("grid_sel")}
    html = _postback_with_retry(session, SEARCH_POSTBACK_JS,
                                {**_search_payload(controls, cand), "timeout_ms": cfg.request_timeout_s * 1000}, cfg)
    parsed = session.eval(PARSE_GRID_JS, grid_arg(html))
    if parsed.get("detail"):
        return [_single_result_parcel(session, parsed["detail"], cfg)], 1
    parcels = _validated_grid(parsed)
    pages = 1
    visited: set[tuple[str, str, str]] = set()

    while pages < cfg.max_pages_per_search:
        nxt = _next_pager(parsed, pages, visited)
        if not nxt:
            break
        visited.add((nxt["target"], nxt["argument"], nxt["label"]))
        time.sleep(cfg.page_delay)
        html = _postback_with_retry(session, POSTBACK_GENERIC_JS,
                                    {"target": nxt["target"],
                                     "argument": nxt["argument"],
                                     "timeout_ms": cfg.request_timeout_s * 1000}, cfg)
        parsed = session.eval(PARSE_GRID_JS, grid_arg(html))
        next_parcels = _validated_grid(parsed)
        if not next_parcels or not any(p.parcel_id not in {q.parcel_id for q in parcels}
                                       for p in next_parcels):
            raise ExtractionError("pagination returned no new parcels; refusing an incomplete result")
        for p in next_parcels:
            if p.parcel_id not in {q.parcel_id for q in parcels}:
                parcels.append(p)
        pages += 1
    if _next_pager(parsed, pages, visited):
        raise ExtractionError(f"search exceeded the {cfg.max_pages_per_search}-page limit; "
                              "refusing to cache an incomplete result")
    return parcels, pages


def _single_result_parcel(session, detail: dict, cfg: Config) -> GridParcel:
    """Validate a redirected report before treating it as a one-parcel search."""
    from .extract import parse_detail
    from .validation import validate_detail

    href, pid = detail.get("href", ""), detail.get("parcel_id", "")
    if not href or not pid or urlsplit(href).netloc != urlsplit(cfg.search_url).netloc:
        raise ExtractionError("single-result report has an invalid parcel link")
    data = fetch_detail(session, href, cfg)
    parsed = parse_detail(data.get("text", ""), html=data.get("html", ""))
    parcel = GridParcel(pid, detail_href=href)
    validate_detail(parsed, parcel)
    parcel.owner = "; ".join(parsed.owner_lines)
    parcel.address = parsed.location_address
    parcel.subdivision = parsed.subdivision
    return parcel


def fetch_detail(session, href: str, cfg: Config) -> dict:
    """Fetch one detail page in-page. Returns {'html': str, 'text': str}."""
    for attempt in range(cfg.request_retries + 1):
        data = session.eval(FETCH_DETAIL_JS, {"url": href, "timeout_ms": cfg.request_timeout_s * 1000})
        if data and not looks_like_challenge(data.get("html", "")):
            if data.get("status", 200) != 200:
                raise ExtractionError(f"detail HTTP {data['status']}: {href}")
            return data
        session.ensure_ready()
    raise RuntimeError(f"detail fetch kept returning challenge pages: {href}")
