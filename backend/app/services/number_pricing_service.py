"""
Number Line-Type & Cost Estimator Service
Uses free prefix heuristics + Twilio Voice Pricing API v2 (cached, $0 lookup fee)
to classify numbers (VoIP / Mobile / Local Landline) and estimate per-minute PSTN rates.
"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from twilio.rest import Client

from app.core.security import decrypt_token
from app.repositories.twilio_repository import TwilioRepository

logger = logging.getLogger("number_pricing")

# Country dial-code table (longest prefix wins)
_COUNTRY_DIAL_CODES: List[Tuple[str, str, str]] = [
    ("+971", "AE", "United Arab Emirates"),
    ("+27", "ZA", "South Africa"),
    ("+91", "IN", "India"),
    ("+44", "GB", "United Kingdom"),
    ("+65", "SG", "Singapore"),
    ("+61", "AU", "Australia"),
    ("+49", "DE", "Germany"),
    ("+33", "FR", "France"),
    ("+1", "US", "United States / Canada"),
]

# Fallback per-minute USD estimates when Twilio Pricing API is unavailable
_FALLBACK_RATES_USD: Dict[Tuple[str, str], float] = {
    ("ZA", "mobile"): 0.15,
    ("ZA", "voip"): 0.055,
    ("ZA", "landline"): 0.045,
    ("ZA", "toll_free"): 0.04,
    ("ZA", "other"): 0.12,
    ("IN", "mobile"): 0.042,
    ("IN", "landline"): 0.042,
    ("IN", "voip"): 0.042,
    ("US", "other"): 0.014,
    ("US", "landline"): 0.014,
    ("US", "mobile"): 0.014,
    ("US", "voip"): 0.014,
    ("GB", "mobile"): 0.045,
    ("GB", "landline"): 0.018,
    ("GB", "voip"): 0.025,
    ("AE", "mobile"): 0.18,
    ("AE", "landline"): 0.14,
    ("AU", "mobile"): 0.055,
    ("AU", "landline"): 0.022,
    ("SG", "mobile"): 0.035,
    ("SG", "landline"): 0.025,
}

# NANP (+1) area codes that are NOT US mainland: they share country code 1 but Twilio
# prices them as separate countries (often at much higher rates than US).
_NANP_CANADA_AREA_CODES = {
    "204", "226", "236", "249", "250", "263", "289", "306", "343", "365", "367", "368",
    "382", "403", "416", "418", "431", "437", "438", "450", "468", "474", "506", "514",
    "519", "548", "579", "581", "584", "587", "604", "613", "639", "647", "672", "683",
    "705", "709", "742", "753", "778", "780", "782", "807", "819", "825", "867", "873",
    "879", "902", "905",
}
_NANP_OTHER_AREA_CODES: Dict[str, Tuple[str, str]] = {
    "242": ("BS", "Bahamas"), "246": ("BB", "Barbados"), "264": ("AI", "Anguilla"),
    "268": ("AG", "Antigua and Barbuda"), "284": ("VG", "British Virgin Islands"),
    "340": ("VI", "US Virgin Islands"), "345": ("KY", "Cayman Islands"),
    "441": ("BM", "Bermuda"), "473": ("GD", "Grenada"), "649": ("TC", "Turks and Caicos"),
    "658": ("JM", "Jamaica"), "876": ("JM", "Jamaica"), "664": ("MS", "Montserrat"),
    "721": ("SX", "Sint Maarten"), "758": ("LC", "Saint Lucia"), "767": ("DM", "Dominica"),
    "784": ("VC", "Saint Vincent and the Grenadines"), "787": ("PR", "Puerto Rico"),
    "939": ("PR", "Puerto Rico"), "809": ("DO", "Dominican Republic"),
    "829": ("DO", "Dominican Republic"), "849": ("DO", "Dominican Republic"),
    "868": ("TT", "Trinidad and Tobago"), "869": ("KN", "Saint Kitts and Nevis"),
    "671": ("GU", "Guam"), "670": ("MP", "Northern Mariana Islands"),
    "684": ("AS", "American Samoa"),
}

# Conservative per-minute fallbacks for NANP non-US destinations (used only when the Twilio
# Pricing API is unreachable). Caribbean routes are frequently an order of magnitude above
# US rates, so unknown ones default HIGH rather than under-reporting. Always flagged approximate.
_NANP_FALLBACK_RATES_USD: Dict[str, float] = {
    "CA": 0.014,
    "PR": 0.05, "VI": 0.05, "GU": 0.05, "MP": 0.10, "AS": 0.10,
}
_NANP_CARIBBEAN_DEFAULT_RATE_USD = 0.30


def _fallback_rate(iso: str, line_type: str) -> float:
    if (iso, line_type) in _FALLBACK_RATES_USD:
        return _FALLBACK_RATES_USD[(iso, line_type)]
    if iso in _NANP_FALLBACK_RATES_USD:
        return _NANP_FALLBACK_RATES_USD[iso]
    if iso in {v[0] for v in _NANP_OTHER_AREA_CODES.values()}:
        return _NANP_CARIBBEAN_DEFAULT_RATE_USD
    return _FALLBACK_RATES_USD.get((iso, "other")) or 0.014


_LINE_TYPE_LABELS: Dict[str, str] = {
    "voip": "VoIP",
    "mobile": "Mobile",
    "landline": "Local",
    "toll_free": "Toll-Free",
    "shared_cost": "Special",
    "other": "Standard",
}

# In-memory cache: (account_sid, iso_country) -> (fetched_at_ts, prefix_entries_list)
_PRICING_CACHE: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
# Per-number exact origination->destination cache: (account_sid, caller_e164, dest_e164) -> (ts, entry)
_NUMBER_PRICING_CACHE: Dict[Tuple[str, str, str], Tuple[float, Dict[str, Any]]] = {}
PRICING_CACHE_TTL_SECONDS = 12 * 3600  # 12 hours
# Exact origination->destination lookups are cached, so a higher cap is affordable.
EXACT_LOOKUP_MAX_NUMBERS = 200
EXACT_LOOKUP_CONCURRENCY = 10


def _normalize_e164(phone_number: str) -> str:
    raw = (phone_number or "").strip()
    digits = "".join(c for c in raw if c.isdigit())
    if not digits:
        return ""
    if raw.startswith("+"):
        return f"+{digits}"
    return f"+{digits}"


def detect_country(phone_number: str) -> Tuple[str, str]:
    """Returns (iso_country, country_name) for an E.164 phone number."""
    e164 = _normalize_e164(phone_number)
    if e164.startswith("+1") and len(e164) >= 5:
        area = e164[2:5]
        if area in _NANP_CANADA_AREA_CODES:
            return "CA", "Canada"
        if area in _NANP_OTHER_AREA_CODES:
            return _NANP_OTHER_AREA_CODES[area]
    for dial_prefix, iso, name in _COUNTRY_DIAL_CODES:
        if e164.startswith(dial_prefix):
            return iso, name
    return "OTHER", "International"


def classify_number_prefix(phone_number: str) -> Dict[str, str]:
    """
    Free, instant prefix-based line-type classifier.
    Returns { e164, iso_country, country_name, line_type, line_type_label }.
    """
    e164 = _normalize_e164(phone_number)
    iso, country_name = detect_country(e164)
    digits = e164.lstrip("+")

    line_type = "other"
    if iso == "ZA" and digits.startswith("27"):
        national = digits[2:]
        if national.startswith("87"):
            line_type = "voip"
        elif national.startswith("80"):
            line_type = "toll_free"
        elif national.startswith(("86", "89")):
            line_type = "shared_cost"
        elif national.startswith(("6", "7", "81", "82", "83", "84")):
            line_type = "mobile"
        elif national[:1] in ("1", "2", "3", "4", "5"):
            line_type = "landline"
    elif iso == "IN" and digits.startswith("91"):
        national = digits[2:]
        if national[:1] in ("6", "7", "8", "9"):
            line_type = "mobile"
        elif national[:1] in ("1", "2", "3", "4"):
            line_type = "landline"
    elif iso == "GB" and digits.startswith("44"):
        national = digits[2:]
        if national.startswith("7"):
            line_type = "mobile"
        elif national.startswith(("1", "2")):
            line_type = "landline"
        elif national.startswith(("3", "5", "8")):
            line_type = "voip"
    elif iso == "AE" and digits.startswith("971"):
        national = digits[3:]
        if national.startswith("5"):
            line_type = "mobile"
        elif national[:1] in ("2", "3", "4", "6", "7", "9"):
            line_type = "landline"
    elif iso == "AU" and digits.startswith("61"):
        national = digits[2:]
        if national.startswith("4"):
            line_type = "mobile"
        elif national[:1] in ("2", "3", "7", "8"):
            line_type = "landline"
    elif iso == "SG" and digits.startswith("65"):
        national = digits[2:]
        if national[:1] in ("8", "9"):
            line_type = "mobile"
        elif national.startswith("6"):
            line_type = "landline"
    elif iso == "US":
        line_type = "other"

    return {
        "e164": e164,
        "iso_country": iso,
        "country_name": country_name,
        "line_type": line_type,
        "line_type_label": _LINE_TYPE_LABELS.get(line_type, "Standard"),
    }


def _infer_line_type_from_friendly_name(friendly_name: str, fallback_type: str) -> str:
    low = (friendly_name or "").lower()
    if "voip" in low:
        return "voip"
    if "mobile" in low or "cellular" in low:
        return "mobile"
    if "toll" in low or "freephone" in low:
        return "toll_free"
    if "landline" in low or "geographic" in low or "fixed" in low or "local" in low:
        return "landline"
    return fallback_type


class NumberPricingService:
    def __init__(self, twilio_repo: Optional[TwilioRepository] = None):
        self.twilio_repo = twilio_repo or TwilioRepository()

    async def _get_twilio_creds(self, organization_id: str) -> Optional[Tuple[str, str]]:
        cfg = await self.twilio_repo.get_by_org(organization_id)
        if not cfg and organization_id != "global":
            cfg = await self.twilio_repo.get_by_org("global")
        if not cfg or not cfg.account_sid or not cfg.encrypted_auth_token:
            return None
        try:
            auth_token = decrypt_token(cfg.encrypted_auth_token)
            if auth_token:
                return cfg.account_sid, auth_token
        except Exception:
            return None
        return None

    async def _get_country_prefix_prices(
        self,
        account_sid: str,
        auth_token: str,
        iso_country: str,
    ) -> List[Dict[str, Any]]:
        if iso_country == "OTHER":
            return []
        cache_key = (account_sid, iso_country)
        now_ts = time.time()
        cached = _PRICING_CACHE.get(cache_key)
        if cached and (now_ts - cached[0]) < PRICING_CACHE_TTL_SECONDS:
            return cached[1]

        def _sync_fetch() -> List[Dict[str, Any]]:
            client = Client(account_sid, auth_token)
            country_pricing = client.pricing.v2.voice.countries(iso_country).fetch()
            entries: List[Dict[str, Any]] = []
            currency = getattr(country_pricing, "price_unit", None) or "USD"
            for row in (getattr(country_pricing, "outbound_prefix_prices", None) or []):
                prefixes = row.get("destination_prefixes") or []
                current_price = row.get("current_price")
                base_price = row.get("base_price")
                friendly_name = row.get("friendly_name") or ""
                try:
                    price_val = float(current_price if current_price is not None else base_price)
                except (TypeError, ValueError):
                    continue
                for pfx in prefixes:
                    clean_pfx = "".join(c for c in str(pfx) if c.isdigit())
                    if clean_pfx:
                        orig_list = [
                            "".join(c for c in str(op) if c.isdigit()) or str(op).upper()
                            for op in (row.get("origination_prefixes") or [])
                        ]
                        entries.append({
                            "prefix": clean_pfx,
                            "origination_prefixes": orig_list,
                            "price": price_val,
                            "friendly_name": friendly_name,
                            "currency": currency,
                        })
            # Longest prefix first for exact matching
            entries.sort(key=lambda e: len(e["prefix"]), reverse=True)
            return entries

        try:
            entries = await asyncio.to_thread(_sync_fetch)
            _PRICING_CACHE[cache_key] = (now_ts, entries)
            return entries
        except Exception as e:
            logger.warning(f"[NumberPricing] Twilio Pricing API fetch failed for {iso_country}: {e}")
            return []

    async def _get_exact_number_price(
        self,
        account_sid: str,
        auth_token: str,
        dest_e164: str,
        caller_e164: str,
    ) -> Optional[Dict[str, Any]]:
        cache_key = (account_sid, caller_e164, dest_e164)
        now_ts = time.time()
        cached = _NUMBER_PRICING_CACHE.get(cache_key)
        if cached and (now_ts - cached[0]) < PRICING_CACHE_TTL_SECONDS:
            return cached[1]

        def _sync_fetch() -> Optional[Dict[str, Any]]:
            client = Client(account_sid, auth_token)
            num_pricing = client.pricing.v2.voice.numbers(dest_e164).fetch(origination_number=caller_e164)
            currency = getattr(num_pricing, "price_unit", None) or "USD"
            prices = getattr(num_pricing, "outbound_call_prices", None) or []
            if not prices:
                return None
            caller_digits = caller_e164.lstrip("+")

            def _row_matches_orig(r: Dict[str, Any]) -> bool:
                origs = r.get("origination_prefixes") or []
                if not origs:
                    return True
                return any(str(op).upper() == "ALL" or caller_digits.startswith("".join(c for c in str(op) if c.isdigit())) for op in origs)

            matching_rows = [r for r in prices if isinstance(r, dict) and _row_matches_orig(r)] or [r for r in prices if isinstance(r, dict)]
            if not matching_rows:
                return None
            # Pick the matching row (prefer highest price if multiple prefixes tie so we never under-report)
            def _row_price(r: Dict[str, Any]) -> float:
                val = r.get("current_price")
                if val is None:
                    val = r.get("base_price")
                return float(val)

            best_row = max(matching_rows, key=_row_price)
            price_val = _row_price(best_row)
            return {
                "price": price_val,
                "currency": currency,
                "friendly_name": f"{getattr(num_pricing, 'country', '') or ''} Outbound ({caller_e164} → {dest_e164})".strip(),
            }

        try:
            entry = await asyncio.to_thread(_sync_fetch)
            if entry:
                _NUMBER_PRICING_CACHE[cache_key] = (now_ts, entry)
            return entry
        except Exception as e:
            logger.warning(f"[NumberPricing] Exact number pricing failed for {dest_e164} (from {caller_e164}): {e}")
            return None

    async def estimate_numbers(
        self,
        organization_id: str,
        phone_numbers: List[str],
        caller_number: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Classifies each phone number (VoIP / Mobile / Local) and estimates per-minute
        outbound PSTN cost using cached Twilio Voice Pricing v2 prefix tables + prefix heuristics.
        """
        unique_numbers = []
        seen = set()
        for raw in phone_numbers:
            if not raw or not str(raw).strip():
                continue
            key = str(raw).strip()
            if key not in seen:
                seen.add(key)
                unique_numbers.append(key)

        creds = await self._get_twilio_creds(organization_id)
        caller_e164 = _normalize_e164(caller_number) if caller_number else ""
        caller_digits = caller_e164.lstrip("+")
        classifications = [classify_number_prefix(num) for num in unique_numbers]
        isos = {c["iso_country"] for c in classifications if c["iso_country"] != "OTHER"}

        country_tables: Dict[str, List[Dict[str, Any]]] = {}
        exact_number_prices: Dict[str, Dict[str, Any]] = {}
        if creds and isos:
            sid, tok = creds
            results = await asyncio.gather(
                *[self._get_country_prefix_prices(sid, tok, iso) for iso in isos],
                return_exceptions=True,
            )
            for iso, res in zip(isos, results):
                if isinstance(res, list):
                    country_tables[iso] = res

            # For small selections (<= 15) with a caller number, query exact origination->destination rate
            if caller_e164 and len(classifications) <= EXACT_LOOKUP_MAX_NUMBERS:
                exact_targets = [c["e164"] for c in classifications if c["e164"]]
                sem = asyncio.Semaphore(EXACT_LOOKUP_CONCURRENCY)

                async def _limited(e164: str):
                    async with sem:
                        return await self._get_exact_number_price(sid, tok, e164, caller_e164)

                exact_results = await asyncio.gather(
                    *[_limited(e164) for e164 in exact_targets],
                    return_exceptions=True,
                )
                for e164, res in zip(exact_targets, exact_results):
                    if isinstance(res, dict):
                        exact_number_prices[e164] = res

        items: List[Dict[str, Any]] = []
        voip_count = 0
        mobile_count = 0
        landline_count = 0
        other_count = 0
        prices: List[float] = []
        currencies: List[str] = []
        used_twilio_api = False
        approximate_count = 0
        fallback_count = 0

        for raw_num, info in zip(unique_numbers, classifications):
            iso = info["iso_country"]
            digits = info["e164"].lstrip("+")
            line_type = info["line_type"]
            price: Optional[float] = None
            friendly = ""
            source = "prefix_estimate"
            approximate = False
            currency = "USD"

            exact = exact_number_prices.get(info["e164"])
            table = country_tables.get(iso) or []
            if exact:
                price = exact["price"]
                currency = exact["currency"] or currency
                friendly = exact["friendly_name"]
                source = "twilio_pricing_api"
                used_twilio_api = True
            else:
                def _orig_matches(row: Dict[str, Any]) -> bool:
                    origs = row.get("origination_prefixes") or []
                    if not caller_digits or not origs:
                        return True
                    return any(o == "ALL" or caller_digits.startswith(o) for o in origs)

                matched = next(
                    (row for row in table if digits.startswith(row["prefix"]) and _orig_matches(row)),
                    None,
                )
                if not matched:
                    # No row matches the caller's origination prefix: use the highest-priced
                    # row for this destination prefix (never under-report) and flag it.
                    candidates = [row for row in table if digits.startswith(row["prefix"])]
                    if candidates:
                        longest = max(len(r["prefix"]) for r in candidates)
                        matched = max(
                            (r for r in candidates if len(r["prefix"]) == longest),
                            key=lambda r: r["price"],
                        )
                        approximate = True
                if matched:
                    price = matched["price"]
                    friendly = matched["friendly_name"]
                    currency = matched["currency"] or currency
                    line_type = _infer_line_type_from_friendly_name(friendly, line_type)
                    source = "twilio_pricing_api"
                    used_twilio_api = True
                else:
                    source = "fallback"
                    approximate = True
                    price = _fallback_rate(iso, line_type)

            if line_type == "voip":
                voip_count += 1
            elif line_type == "mobile":
                mobile_count += 1
            elif line_type == "landline":
                landline_count += 1
            else:
                other_count += 1

            if approximate:
                approximate_count += 1
            if source == "fallback":
                fallback_count += 1
            currencies.append(currency)
            prices.append(price)
            items.append({
                "phone_number": raw_num,
                "e164": info["e164"],
                "iso_country": iso,
                "country_name": info["country_name"],
                "line_type": line_type,
                "line_type_label": _LINE_TYPE_LABELS.get(line_type, "Standard"),
                "price_per_minute": round(price, 4),
                "currency": currency,
                "carrier_route": friendly or f"{info['country_name']} ({_LINE_TYPE_LABELS.get(line_type, 'Standard')})",
                "source": source,
                "approximate": approximate,
            })

        distinct_currencies = sorted(set(currencies))
        currency = distinct_currencies[0] if len(distinct_currencies) == 1 else "USD"
        if fallback_count == len(items) and items:
            pricing_source = "prefix_estimate"
        elif fallback_count or approximate_count:
            pricing_source = "mixed"
        else:
            pricing_source = "twilio_pricing_api" if used_twilio_api else "prefix_estimate"

        total_est = round(sum(prices), 4) if prices else 0.0
        avg_est = round(total_est / len(prices), 4) if prices else 0.0
        return {
            "items": items,
            "summary": {
                "total_numbers": len(items),
                "caller_number": caller_e164 or None,
                "voip_count": voip_count,
                "mobile_count": mobile_count,
                "landline_count": landline_count,
                "other_count": other_count,
                "min_per_min": round(min(prices), 4) if prices else 0.0,
                "max_per_min": round(max(prices), 4) if prices else 0.0,
                "avg_per_min": avg_est,
                "estimated_1min_total": total_est,
                "currency": currency,
                "pricing_source": pricing_source,
                "approximate_count": approximate_count,
                "fallback_count": fallback_count,
                "mixed_currencies": len(distinct_currencies) > 1,
                "billing_note": "Per-minute Programmable Voice rate; Twilio bills each call rounded up to the next full minute.",
            },
        }
