"""ODMD monthly passenger-car bulletin discovery, download, extraction, and safe merge.

Strictly separates single-month (`monthly`) and cumulative (`ytd`) observations,
records full provenance (source_url, period, source_page, source_sha256), and
quarantines unknown layouts or altered historical reports instead of overwriting data.
"""

from __future__ import annotations

import calendar
import hashlib
import html
import http.cookiejar
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

from src.market_reports import ReviewRequired

ODMD_BASE_URL = "https://www.odmd.org.tr/web_2837_1/"
ODMD_PRESS_URL = urljoin(ODMD_BASE_URL, "neuralnetwork.aspx?type=35")
PARSER_VERSION = "odmd-monthly-1"

TR_MONTHS: Dict[str, int] = {
    "Ocak": 1, "Şubat": 2, "Mart": 3, "Nisan": 4, "Mayıs": 5, "Haziran": 6,
    "Temmuz": 7, "Ağustos": 8, "Eylül": 9, "Ekim": 10, "Kasım": 11, "Aralık": 12,
}
FUEL_LABELS = [
    "Benzin", "Dizel", "Otogaz", "Hibrit", "Plug-In Hibrit",
    "Mild Hibrit", "Elektrik", "Saf Elektrik", "Uzatılmış Menzil", "Toplam",
]
_INT_RE = r"(?:0|[1-9]\d{0,2}(?:\.\d{3})+|[1-9]\d*)"
_PCT_RE = r"\d+(?:,\d+)?%"
_TITLE_RE = re.compile(r"(20\d{2})\s+(\S+)\s+Otomobil ve Hafif Ticari Araç Pazar Değerlendirme")


def _parse_tr_int(value: str) -> int:
    if not re.fullmatch(_INT_RE, value):
        raise ReviewRequired(f"Geçersiz Türkçe tam sayı: {value}")
    return int(value.replace(".", ""))


def _parse_tr_pct(value: str) -> float:
    if not re.fullmatch(_PCT_RE, value):
        raise ReviewRequired(f"Geçersiz yüzde değeri: {value}")
    result = float(value[:-1].replace(",", "."))
    if not 0.0 <= result <= 100.0:
        raise ReviewRequired(f"Yüzde 0..100 dışında: {result}")
    return result


def _extract_odmd_links_from_html(page_html: str, start_year: int = 2025) -> Tuple[List[Dict[str, Any]], bool]:
    """Parses both live ODMD `primary_id` entries and direct `.pdf` anchor links."""
    found: List[Dict[str, Any]] = []
    reached_older = False

    # Live ODMD listing pattern: primary_id=NNNN ... >2026 Kasım Otomobil ve Hafif Ticari Araç Pazar Değerlendirme<
    for report_id, raw_title in re.findall(r"primary_id=(\d+)[^>]*>\s*(20\d{2}[^<]+)", page_html):
        title = " ".join(html.unescape(raw_title).split())
        match = _TITLE_RE.search(title)
        if not match or match.group(2) not in TR_MONTHS:
            continue
        year = int(match.group(1))
        if year < start_year:
            reached_older = True
            continue
        found.append({
            "report_id": report_id,
            "title": match.group(0),
            "year": year,
            "month": TR_MONTHS[match.group(2)],
            "source_url": (
                f"{ODMD_BASE_URL}wf_docudownload.aspx?primary_id={report_id}"
                "&type=35&target=categorial1&detail=single&sp_table=&sp_primary="
                "&sp_table_extra=&openfrom=sortial&downloadfirst=yes"
            ),
        })

    # Fallback / offline HTML direct PDF links
    link_re = re.compile(r'<a[^>]+href=["\']([^"\']+\.pdf[^"\']*)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
    for href, raw_text in link_re.findall(page_html):
        title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw_text)).split())
        match = _TITLE_RE.search(title)
        if not match or match.group(2) not in TR_MONTHS:
            continue
        year = int(match.group(1))
        if year < start_year:
            reached_older = True
            continue
        found.append({
            "title": match.group(0),
            "year": year,
            "month": TR_MONTHS[match.group(2)],
            "source_url": urljoin(ODMD_BASE_URL, href),
        })

    return found, reached_older


def discover_odmd_reports(
    page_html: Optional[str] = None,
    start_year: int = 2025,
    timeout: int = 40,
) -> List[Dict[str, Any]]:
    """Discovers ODMD monthly press bulletin links (paginates live ODMD listing when page_html is None)."""
    discovered: List[Dict[str, Any]] = []
    seen_keys = set()

    if page_html is not None:
        items, _ = _extract_odmd_links_from_html(page_html, start_year=start_year)
        for item in items:
            key = (item["year"], item["month"], item["source_url"])
            if key not in seen_keys:
                seen_keys.add(key)
                discovered.append(item)
        return sorted(discovered, key=lambda item: (item["year"], item["month"]))

    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    for page in range(1, 17):
        url = (
            ODMD_PRESS_URL
            if page == 1
            else f"{ODMD_BASE_URL}sortial.aspx?linkpos={page}&target=categorial1&type=35&detail=single&language_id=1"
        )
        req = Request(url, headers={"User-Agent": "Capstone-EV-Analytics/1.0", "Referer": ODMD_PRESS_URL})
        with opener.open(req, timeout=timeout) as resp:
            chunk = resp.read().decode("utf-8", errors="replace")
        items, reached_older = _extract_odmd_links_from_html(chunk, start_year=start_year)
        for item in items:
            key = (item["year"], item["month"])
            if key not in seen_keys:
                seen_keys.add(key)
                discovered.append(item)
        if reached_older:
            break

    return sorted(discovered, key=lambda item: (item["year"], item["month"]))


def download_odmd_pdf(url: str, timeout: int = 40, opener: Any = None) -> Tuple[bytes, str]:
    """Downloads an ODMD PDF from the verified public ODMD host with bounded size & timeout."""
    if urlsplit(url).hostname != "www.odmd.org.tr":
        raise ReviewRequired(f"Yalnızca resmî ODMD alan adı desteklenir: {url}")
    safe_url = quote(url, safe=":/?&=%")
    if opener is None:
        opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        if "wf_docudownload.aspx" in safe_url:
            # ODMD download endpoint requires an active session cookie from the listing page.
            prime_req = Request(ODMD_PRESS_URL, headers={"User-Agent": "Capstone-EV-Analytics/1.0"})
            with opener.open(prime_req, timeout=timeout) as prime_resp:
                prime_resp.read(65536)
    req = Request(safe_url, headers={"User-Agent": "Capstone-EV-Analytics/1.0", "Referer": ODMD_PRESS_URL})
    with opener.open(req, timeout=timeout) as resp:
        if urlsplit(resp.url).hostname != "www.odmd.org.tr":
            raise ReviewRequired(f"Beklenmeyen yönlendirme alan adı: {resp.url}")
        data = resp.read(15_000_001)
    if len(data) > 15_000_000:
        raise ReviewRequired(f"ODMD PDF boyut sınırını (15 MB) aştı: {url}")
    if not data.startswith(b"%PDF-"):
        raise ReviewRequired(f"İndirilen dosya PDF değil: {url}")
    return data, hashlib.sha256(data).hexdigest()


def parse_odmd_ek5_table(text: str, expected_month: int, year: int, cumulative: bool = False) -> Dict[str, Dict[str, Any]]:
    """Parses and arithmetically validates an ODMD Ek 5 passenger-car fuel table."""
    t = " ".join(text.split())
    if "Ek 5:" not in t or "MOTOR TİPİ" not in t:
        raise ReviewRequired("Beklenen Ek 5 otomobil motor tipi tablosu bulunamadı.")
    body, header = t.split("MOTOR TİPİ", 1)
    month_name = next(k for k, v in TR_MONTHS.items() if v == expected_month)
    period = (f"Ocak-{month_name}") if cumulative else month_name
    pattern = re.escape(period).replace(r"\-", r"\s*-\s*")
    if not re.search(pattern + rf"\s+{year - 1}\s+" + pattern + rf"\s+{year}\b", header):
        raise ReviewRequired(f"Tablo başlığı beklenen dönemle uyuşmuyor: {period} {year}")

    rows: Dict[str, Dict[str, Any]] = {}
    for label in FUEL_LABELS:
        pat = r"(?<!\S)" + re.escape(label) + rf"\s+({_INT_RE})\s+({_PCT_RE})\s+({_INT_RE})\s+({_PCT_RE})(?!\S)"
        matches = list(re.finditer(pat, body))
        if label == "Elektrik":
            matches = [m for m in matches if not body[: m.start()].endswith("Saf ")]
        if label == "Hibrit":
            matches = [m for m in matches if not body[: m.start()].endswith(("Plug-In ", "Mild "))]
            if len(matches) != 2:
                raise ReviewRequired("Hibrit satır hiyerarşisi değişmiş.")
        elif len(matches) != 1:
            raise ReviewRequired(f"Eksik veya belirsiz satır: {label}")
        m = matches[0]
        rows[label] = {
            "previous": _parse_tr_int(m.group(1)),
            "previous_share": _parse_tr_pct(m.group(2)),
            "current": _parse_tr_int(m.group(3)),
            "share": _parse_tr_pct(m.group(4)),
        }
        if label == "Hibrit":
            m2 = matches[1]
            rows["conventional_hybrid"] = {
                "previous": _parse_tr_int(m2.group(1)),
                "current": _parse_tr_int(m2.group(3)),
            }

    for col, share_col in (("current", "share"), ("previous", "previous_share")):
        total = rows["Toplam"][col]
        if total <= 0:
            raise ReviewRequired("Toplam otomobil satışı pozitif değil.")
        if sum(rows[k][col] for k in ("Benzin", "Dizel", "Otogaz", "Hibrit", "Elektrik")) != total:
            raise ReviewRequired("Üst yakıt kategorileri toplama eşit değil.")
        if rows["Saf Elektrik"][col] + rows["Uzatılmış Menzil"][col] != rows["Elektrik"][col]:
            raise ReviewRequired("Elektrik alt kategorileri toplama eşit değil.")
        if sum(rows[k][col] for k in ("conventional_hybrid", "Plug-In Hibrit", "Mild Hibrit")) != rows["Hibrit"][col]:
            raise ReviewRequired("Hibrit alt kategorileri toplama eşit değil.")
        for label in FUEL_LABELS:
            if abs(100.0 * rows[label][col] / total - rows[label][share_col]) > 0.11:
                raise ReviewRequired(f"Adet/pay uyuşmazlığı: {label}")
    return rows


def extract_odmd_observations(pdf_bytes: bytes, title: str, source_url: str) -> List[Dict[str, Any]]:
    """Extracts validated monthly and YTD passenger-car observations from an ODMD PDF."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ReviewRequired("Girdi geçerli PDF değil.")
    match = _TITLE_RE.fullmatch(title.strip())
    if not match or match.group(2) not in TR_MONTHS:
        raise ReviewRequired(f"Tanınmayan ODMD rapor başlığı: {title}")
    year, month = int(match.group(1)), TR_MONTHS[match.group(2)]
    digest = hashlib.sha256(pdf_bytes).hexdigest()

    try:
        try:
            import pymupdf as fitz  # PyMuPDF >= 1.24
        except ImportError:
            import fitz  # PyMuPDF legacy alias
    except ImportError as exc:
        raise RuntimeError("ODMD PDF ayrıştırması için PyMuPDF (pymupdf) paketi gereklidir.") from exc

    last_day = calendar.monthrange(year, month)[1]
    period_end = f"{year:04d}-{month:02d}-{last_day:02d}"
    observations: List[Dict[str, Any]] = []

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        page_texts = [p.get_text() for p in doc]

    candidates: List[Tuple[int, str, int]] = []
    for idx, text in enumerate(page_texts, start=1):
        if "MOTOR TİPİ" not in text or "Saf Elektrik" not in text:
            continue
        if "Ek 5:" in text:
            candidates.append((idx, text, idx))
        elif idx > 1 and "Ek 5:" in page_texts[idx - 2] and "Ek 10:" not in text:
            # Observed April 2025 layout: Ek 5 heading on preceding page.
            candidates.append((idx, "Ek 5:\n" + text, idx - 1))

    for cumulative, period_type in ((False, "monthly"), (True, "ytd")):
        if month == 1 and cumulative:
            # January YTD equals January monthly
            if observations:
                ytd_copy = dict(observations[0])
                ytd_copy["period_type"] = "ytd"
                observations.append(ytd_copy)
            continue

        matched_rows = None
        matched_page = None
        matched_heading_page = None
        for page_num, text, heading_page in candidates:
            try:
                matched_rows = parse_odmd_ek5_table(text, month, year, cumulative=cumulative)
                matched_page = page_num
                matched_heading_page = heading_page
                break
            except ReviewRequired:
                continue

        if matched_rows is None or matched_page is None:
            raise ReviewRequired(f"{title} içinde geçerli {period_type} Ek 5 tablosu bulunamadı.")

        total = matched_rows["Toplam"]["current"]
        bev = matched_rows["Saf Elektrik"]["current"]
        prev_bev = matched_rows["Saf Elektrik"]["previous"]
        yoy = ((bev - prev_bev) / prev_bev * 100.0) if prev_bev > 0 else None
        period_start = f"{year:04d}-01-01" if cumulative else f"{year:04d}-{month:02d}-01"
        observations.append({
            "period_start": period_start,
            "period_end": period_end,
            "period_type": period_type,
            "geography": "TR",
            "vehicle_scope": "passenger_car",
            "total_car_sales": total,
            "bev_sales": bev,
            "bev_share_reported_pct": matched_rows["Saf Elektrik"]["share"],
            "bev_share_calculated_pct": round(100.0 * bev / total, 6),
            "electric_including_range_extenders_sales": matched_rows["Elektrik"]["current"],
            "range_extender_sales": matched_rows["Uzatılmış Menzil"]["current"],
            "phev_sales": matched_rows["Plug-In Hibrit"]["current"],
            "previous_year_bev_sales": prev_bev,
            "bev_yoy_calculated_pct": round(yoy, 6) if yoy is not None else None,
            "report_title": title.strip(),
            "source_url": source_url,
            "source_page": matched_page,
            "source_heading_page": matched_heading_page,
            "source_sha256": digest,
            "parser_version": PARSER_VERSION,
            "validation": "arithmetic_checks_passed",
        })

    return observations


def merge_odmd_observations(
    existing: List[Dict[str, Any]],
    incoming: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """Merges new validated ODMD records without duplicating or overwriting altered records.

    Returns (merged_records, review_items, added_count).
    """
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for rec in existing:
        by_key[(str(rec["period_end"]), str(rec["period_type"]))] = dict(rec)

    review_items: List[Dict[str, Any]] = []
    added = 0
    core_fields = ("total_car_sales", "bev_sales", "bev_share_reported_pct", "previous_year_bev_sales")

    for rec in incoming:
        if rec.get("period_type") not in ("monthly", "ytd"):
            review_items.append({"source": "odmd", "reason": "Geçersiz period_type", "record": rec})
            continue
        key = (str(rec["period_end"]), str(rec["period_type"]))
        if key not in by_key:
            by_key[key] = dict(rec)
            added += 1
            continue

        old = by_key[key]
        same_hash = old.get("source_sha256") == rec.get("source_sha256")
        same_values = all(old.get(f) == rec.get(f) for f in core_fields)
        if same_hash and same_values:
            continue  # Already recorded verbatim

        # Modified source PDF or changed numbers: quarantine and keep existing verified record
        review_items.append({
            "source": "odmd",
            "reason": "Mevcut dönem için değiştirilmiş rapor/sayı tespit edildi; eski doğrulanmış kayıt korundu.",
            "period_end": key[0],
            "period_type": key[1],
            "existing_sha256": old.get("source_sha256"),
            "incoming_sha256": rec.get("source_sha256"),
            "existing_bev_sales": old.get("bev_sales"),
            "incoming_bev_sales": rec.get("bev_sales"),
            "source_url": rec.get("source_url"),
        })

    merged = sorted(by_key.values(), key=lambda r: (str(r["period_end"]), 0 if r["period_type"] == "monthly" else 1))
    return merged, review_items, added
