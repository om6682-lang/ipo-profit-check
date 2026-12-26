#!/usr/bin/env python3
"""
Daily Auto-Sync script for IPO Profit Check (zero external dependencies).

Priority order:
1. Custom JSON API via IPO_API_URL (with optional IPO_API_KEY & IPO_API_HEADER)
2. Official NSE India public IPO JSON endpoints (with standard CookieJar session)
3. Graceful fallback: keep existing public/data/ipos.json intact

Always:
- Merges data/user_overrides.json (so RHP ratios & custom notes survive syncs)
- Recomputes each IPO's lifecycle status (upcoming / open / closed / listed) using IST date
- Never wipes good data on temporary network errors or bot/access blocks
"""

from __future__ import annotations

import datetime as dt
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "public" / "data" / "ipos.json"
OVERRIDES_FILE = ROOT_DIR / "data" / "user_overrides.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST)


def format_ist(d: dt.datetime) -> str:
    return d.strftime("%d %b %Y, %I:%M %p IST")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:64] or "ipo-item"


def parse_number(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_price_band(raw: str | None) -> tuple[str | None, float | None]:
    if not raw:
        return None, None
    nums = [parse_number(x) for x in re.findall(r"[0-9]+(?:\.[0-9]+)?", str(raw).replace(",", ""))]
    nums = [n for n in nums if n is not None and n > 0]
    if not nums:
        return str(raw).strip(), None
    if len(nums) >= 2:
        lo, hi = min(nums[0], nums[1]), max(nums[0], nums[1])
        return f"₹{lo:g} – ₹{hi:g}", hi
    return f"₹{nums[0]:g}", nums[0]


def parse_iso_date(raw: Any) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %B %Y"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def fmt_short_date(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        d = dt.datetime.strptime(iso, "%Y-%m-%d")
        return d.strftime("%d %b")
    except ValueError:
        return iso


def compute_status(item: dict[str, Any], today_str: str) -> str:
    if item.get("actualListingPrice"):
        return "listed"
    open_d = item.get("openDate")
    close_d = item.get("closeDate")
    list_d = item.get("listingDate")
    if list_d and today_str >= list_d:
        return "listed"
    if open_d and close_d:
        if today_str < open_d:
            return "upcoming"
        if open_d <= today_str <= close_d:
            return "open"
        return "closed"
    if open_d and today_str < open_d:
        return "upcoming"
    return item.get("status") or "upcoming"


def build_date_label(item: dict[str, Any]) -> str:
    st = item.get("status")
    od = fmt_short_date(item.get("openDate"))
    cd = fmt_short_date(item.get("closeDate"))
    ld = fmt_short_date(item.get("listingDate"))
    if st == "listed":
        if item.get("actualListingPrice") and ld:
            return f"Listed {ld} (Actual Result)"
        return f"Listed {ld}".strip() or "Listed"
    if st == "open" and cd:
        return f"OPEN NOW · Closes {cd}" + (f" · Lists {ld}" if ld else "")
    if st == "closed":
        return (f"Closed {cd}" if cd else "Closed") + (f" · Lists {ld}" if ld else "")
    if od and cd:
        return f"Opens {od} – {cd}" + (f" · Lists {ld}" if ld else "")
    return item.get("dateLabel") or "Dates TBA"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def normalize_custom_record(raw: dict[str, Any], source_label: str) -> dict[str, Any] | None:
    name = raw.get("name") or raw.get("companyName") or raw.get("company_name") or raw.get("symbol")
    if not name:
        return None
    band_raw = raw.get("priceBand") or raw.get("price_band") or raw.get("issuePrice") or raw.get("issue_price")
    band_str, upper = parse_price_band(str(band_raw) if band_raw is not None else None)
    issue_price = parse_number(raw.get("issuePrice") or raw.get("issue_price") or raw.get("upperPrice")) or upper
    if not issue_price:
        return None
    seg_raw = str(raw.get("segment") or raw.get("series") or raw.get("category") or "Mainboard").upper()
    segment = "SME" if "SME" in seg_raw else "Mainboard"
    lot_size = int(parse_number(raw.get("lotSize") or raw.get("lot_size") or raw.get("bidLot")) or 1)
    min_lots = int(parse_number(raw.get("minLots") or raw.get("min_lots")) or (2 if segment == "SME" else 1))
    return {
        "id": raw.get("id") or raw.get("slug") or slugify(name),
        "name": str(name).strip(),
        "symbol": str(raw.get("symbol") or "").strip().upper(),
        "sector": str(raw.get("sector") or raw.get("industry") or "General").strip(),
        "segment": segment,
        "openDate": parse_iso_date(raw.get("openDate") or raw.get("open_date") or raw.get("issueStartDate")),
        "closeDate": parse_iso_date(raw.get("closeDate") or raw.get("close_date") or raw.get("issueEndDate")),
        "listingDate": parse_iso_date(raw.get("listingDate") or raw.get("listing_date")),
        "priceBand": band_str or f"₹{issue_price:g}",
        "issuePrice": issue_price,
        "actualListingPrice": parse_number(raw.get("actualListingPrice") or raw.get("listingPrice")),
        "lotSize": max(1, lot_size),
        "minLots": max(1, min_lots),
        "issueSizeCr": parse_number(raw.get("issueSizeCr") or raw.get("issue_size_cr") or raw.get("issueSize")),
        "freshPct": parse_number(raw.get("freshPct") or raw.get("fresh_pct")),
        "gmp": parse_number(raw.get("gmp")),
        "gmpNote": str(raw.get("gmpNote") or ("Synced estimate" if raw.get("gmp") is not None else "Not provided")),
        "overallSub": parse_number(raw.get("overallSub") or raw.get("overall_sub") or raw.get("subscription")),
        "qib": parse_number(raw.get("qib") or raw.get("qibSub")),
        "nii": parse_number(raw.get("nii") or raw.get("niiSub") or raw.get("hni")),
        "retail": parse_number(raw.get("retail") or raw.get("retailSub")),
        "pe": parse_number(raw.get("pe")),
        "peerPe": parse_number(raw.get("peerPe") or raw.get("peer_pe")),
        "growth": parse_number(raw.get("growth") or raw.get("revenueGrowth")),
        "roe": parse_number(raw.get("roe")),
        "debt": str(raw.get("debt") or "unknown").lower(),
        "mood": str(raw.get("mood") or "neutral").lower(),
        "source": source_label,
        "sourceNote": str(raw.get("sourceNote") or f"Auto-synced from {source_label}."),
    }


def fetch_custom_api() -> tuple[list[dict[str, Any]], str] | None:
    url = os.environ.get("IPO_API_URL", "").strip()
    if not url:
        return None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    api_key = os.environ.get("IPO_API_KEY", "").strip()
    key_header = os.environ.get("IPO_API_HEADER", "Authorization").strip()
    if api_key:
        if key_header.lower() == "authorization" and not api_key.lower().startswith("bearer "):
            headers[key_header] = f"Bearer {api_key}"
        else:
            headers[key_header] = api_key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        rows = payload if isinstance(payload, list) else (payload.get("ipos") or payload.get("data") or [])
        normalized = [n for r in rows if isinstance(r, dict) and (n := normalize_custom_record(r, "Custom IPO API"))]
        if normalized:
            return normalized, f"Custom API ({url.split('/')[2]})"
    except Exception as exc:
        print(f"[sync] Custom API failed: {exc}", file=sys.stderr)
    return None


def fetch_nse_public_ipos() -> tuple[list[dict[str, Any]], str] | None:
    """Polite standard fetch from NSE India's public IPO JSON endpoints."""
    if os.environ.get("DISABLE_NSE_FETCH", "").strip() == "1":
        return None
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    base_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-IN,en;q=0.9",
        "Referer": "https://www.nseindia.com/market-data/all-upcoming-issues-ipo",
    }
    try:
        warm = urllib.request.Request("https://www.nseindia.com/", headers={"User-Agent": USER_AGENT})
        with opener.open(warm, timeout=12):
            pass

        results: dict[str, dict[str, Any]] = {}
        endpoints = [
            "https://www.nseindia.com/api/ipo-current-issue",
            "https://www.nseindia.com/api/all-upcoming-issues?category=ipo",
        ]
        for ep in endpoints:
            req = urllib.request.Request(ep, headers=base_headers)
            with opener.open(req, timeout=15) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8"))
            if not isinstance(data, list):
                continue
            for row in data:
                if not isinstance(row, dict):
                    continue
                name = row.get("companyName") or row.get("symbol")
                if not name:
                    continue
                band_raw = row.get("issuePrice") or row.get("priceBand")
                band_str, upper = parse_price_band(str(band_raw) if band_raw else None)
                if not upper:
                    continue
                series = str(row.get("series") or "EQ").upper()
                segment = "SME" if series in ("SM", "ST", "SME") else "Mainboard"
                # Compute overall subscription multiple when shares offered > 0
                shares_offered = parse_number(row.get("noOfSharesOffered"))
                shares_bid = parse_number(row.get("noOfsharesBid"))
                overall_sub = None
                if shares_offered and shares_bid and shares_offered > 0:
                    overall_sub = round(shares_bid / shares_offered, 2)
                key = slugify(name)
                results[key] = {
                    "id": key,
                    "name": str(name).strip(),
                    "symbol": str(row.get("symbol") or "").strip().upper(),
                    "sector": str(row.get("issueType") or "NSE Listed").strip(),
                    "segment": segment,
                    "openDate": parse_iso_date(row.get("issueStartDate")),
                    "closeDate": parse_iso_date(row.get("issueEndDate")),
                    "listingDate": parse_iso_date(row.get("listingDate")),
                    "priceBand": band_str or f"₹{upper:g}",
                    "issuePrice": upper,
                    "actualListingPrice": None,
                    "lotSize": int(parse_number(row.get("lotSize") or row.get("bidLot")) or 1),
                    "minLots": 2 if segment == "SME" else 1,
                    "issueSizeCr": parse_number(row.get("issueSize")),
                    "freshPct": None,
                    "gmp": None,
                    "gmpNote": "Exchange official feed (no unofficial GMP)",
                    "overallSub": overall_sub,
                    "qib": None,
                    "nii": None,
                    "retail": None,
                    "pe": None,
                    "peerPe": None,
                    "growth": None,
                    "roe": None,
                    "debt": "unknown",
                    "mood": "neutral",
                    "source": "NSE India Public Feed",
                    "sourceNote": "Live calendar & subscription fetched from NSE India public endpoint.",
                }
        if results:
            return list(results.values()), "NSE India Public Feed"
    except urllib.error.HTTPError as exc:
        print(f"[sync] NSE public endpoint returned HTTP {exc.code} (skipping cleanly).", file=sys.stderr)
    except Exception as exc:
        print(f"[sync] NSE fetch unavailable: {exc}", file=sys.stderr)
    return None


def merge_records(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for item in existing:
        k = item.get("symbol") or item.get("id") or slugify(item.get("name", ""))
        by_key[k.upper()] = dict(item)

    for item in incoming:
        k = (item.get("symbol") or item.get("id") or slugify(item.get("name", ""))).upper()
        if k in by_key:
            prev = by_key[k]
            merged = {**prev}
            for field, val in item.items():
                if val is not None and val != "":
                    merged[field] = val
            by_key[k] = merged
        else:
            by_key[k] = item
    return list(by_key.values())


def apply_overrides(items: list[dict[str, Any]], overrides: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(overrides, dict):
        return items
    for item in items:
        patch = overrides.get(item.get("id")) or overrides.get(item.get("symbol", ""))
        if isinstance(patch, dict):
            for k, v in patch.items():
                if k.startswith("_"):
                    continue
                item[k] = v
    return items


def sort_key(item: dict[str, Any]) -> tuple[int, str]:
    order = {"open": 0, "upcoming": 1, "closed": 2, "listed": 3}
    st = item.get("status", "upcoming")
    return (order.get(st, 4), item.get("openDate") or "9999-99-99")


def run_sync() -> dict[str, Any]:
    now = now_ist()
    today_str = now.strftime("%Y-%m-%d")
    ts_iso = now.isoformat(timespec="seconds")
    ts_ist = format_ist(now)

    db = load_json(DATA_FILE, {"schemaVersion": 1, "syncHistory": [], "ipos": []})
    existing_ipos = db.get("ipos") if isinstance(db.get("ipos"), list) else []
    overrides = load_json(OVERRIDES_FILE, {})

    fetched = fetch_custom_api() or fetch_nse_public_ipos()
    if fetched:
        incoming_ipos, source_name = fetched
        merged_ipos = merge_records(existing_ipos, incoming_ipos)
        status = "ok"
        message = f"Synced {len(incoming_ipos)} records from {source_name}. Total tracked: {len(merged_ipos)}."
    else:
        merged_ipos = existing_ipos
        source_name = db.get("source") or "Local Snapshot"
        status = "fallback"
        message = "Live exchange feed unreachable (or blocked in this environment). Preserved existing records & refreshed IST lifecycle statuses."

    merged_ipos = apply_overrides(merged_ipos, overrides)
    for item in merged_ipos:
        item["status"] = compute_status(item, today_str)
        item["dateLabel"] = build_date_label(item)
    merged_ipos.sort(key=sort_key)

    history = db.get("syncHistory") if isinstance(db.get("syncHistory"), list) else []
    history.insert(0, {
        "timeIST": ts_ist,
        "source": source_name,
        "status": status,
        "count": len(merged_ipos),
    })
    history = history[:20]

    new_db = {
        "schemaVersion": 1,
        "updatedAt": ts_iso,
        "updatedAtIST": ts_ist,
        "nextScheduledIST": "Daily 8:30 AM & 5:30 PM IST",
        "source": source_name,
        "lastSyncStatus": status,
        "syncMessage": message,
        "syncHistory": history,
        "ipos": merged_ipos,
    }

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(new_db, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[sync] {status.upper()} | {ts_ist} | {message}")
    return new_db


if __name__ == "__main__":
    run_sync()
