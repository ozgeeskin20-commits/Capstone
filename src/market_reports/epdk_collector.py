"""EPDK monthly charging-service report discovery, download, extraction, and strict validation.

Explicitly validates:
- Report month format (`YYYY-MM`, non-future, >= 2025-01).
- Explicit physical units (`MW` for installed power, `MWh` for monthly consumption; rejects kWh/dakika).
- AC + DC == sockets reconciliation and positive stock/power/energy values.
- Separation of EPDK/TUIK EV stock from ODMD passenger-car sales.
- Unknown or changed PDF layouts fail closed into `ReviewRequired` rather than guessing.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from src.market_reports import ReviewRequired

EPDK_REPORTS_URL = "https://www.epdk.gov.tr/Detay/Icerik/3-0-222/enerji-donusumusarj-hizmeti-piyasasi--istatistik"
_NUM_RE = r"(?<![\w.])\d+(?:\.\d{3})*(?:,\d+)?(?![\w.])"
_MONTH_RE = re.compile(r"^20\d{2}-(0[1-9]|1[0-2])$")
TR_MONTH_NAMES = {
    1: ("Ocak", "Oca"), 2: ("Şubat", "Şub"), 3: ("Mart", "Mar"),
    4: ("Nisan", "Nis"), 5: ("Mayıs", "May"), 6: ("Haziran", "Haz"),
    7: ("Temmuz", "Tem"), 8: ("Ağustos", "Ağu"), 9: ("Eylül", "Eyl"),
    10: ("Ekim", "Eki"), 11: ("Kasım", "Kas"), 12: ("Aralık", "Ara"),
}


def _parse_tr_number(token: str) -> Any:
    return float(token.replace(".", "").replace(",", ".")) if "," in token else int(token.replace(".", ""))


def _month_shift(month: str, offset: int) -> str:
    y, m = map(int, month.split("-"))
    total = y * 12 + (m - 1) + offset
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _prefix_values(text: str, count: int = 13) -> List[Any]:
    tokens = re.findall(_NUM_RE, text)
    try:
        first_zero = next(i for i, tok in enumerate(tokens) if tok == "0")
    except StopIteration as exc:
        raise ReviewRequired("Grafik ekseni sıfır başlangıcı bulunamadı.") from exc
    values = [_parse_tr_number(t) for t in tokens[:first_zero]]
    if len(values) != count:
        raise ReviewRequired(f"Grafikte beklenen {count} değer yerine {len(values)} değer bulundu.")
    return values


def _tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def discover_epdk_reports(
    page_html: Optional[str] = None,
    start_year: int = 2025,
    timeout: int = 30,
) -> List[Dict[str, Any]]:
    """Discovers EPDK monthly report download links with period metadata (`YYYY-MM`)."""
    if page_html is None:
        req = Request(EPDK_REPORTS_URL, headers={"User-Agent": "Capstone-EV-Analytics/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            page_html = resp.read().decode("utf-8", errors="replace")

    name_to_num = {_tr_lower(full): num for num, (full, _) in TR_MONTH_NAMES.items()}
    anchor_re = re.compile(r"<a\b([^>]+)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
    href_re = re.compile(r'href=["\']([^"\']*DownloadDocument[^"\']*)["\']', re.IGNORECASE)
    title_re = re.compile(r'title=["\']([^"\']+)["\']', re.IGNORECASE)
    discovered: List[Dict[str, Any]] = []
    seen = set()

    for attrs, raw_inner in anchor_re.findall(page_html):
        href_match = href_re.search(attrs)
        if not href_match:
            continue
        href = html.unescape(href_match.group(1))
        inner_text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw_inner)).split())
        title_match = title_re.search(attrs)
        title_attr = " ".join(html.unescape(title_match.group(1)).split()) if title_match else ""
        label = title_attr or inner_text
        if not label:
            continue
        year_match = re.search(r"(20\d{2})", label)
        lowered = _tr_lower(label)
        month_num = next((num for name, num in name_to_num.items() if name in lowered), None)
        if not year_match or month_num is None:
            continue
        year = int(year_match.group(1))
        if year < start_year:
            continue
        period = f"{year:04d}-{month_num:02d}"
        full_url = urljoin("https://www.epdk.gov.tr", href)
        if (period, full_url) in seen:
            continue
        seen.add((period, full_url))
        discovered.append({"period": period, "title": label, "source_url": full_url})
    return sorted(discovered, key=lambda r: r["period"])


def download_epdk_pdf(url: str, timeout: int = 40) -> Tuple[bytes, str]:
    """Downloads an EPDK monthly report PDF from www.epdk.gov.tr and returns (bytes, sha256)."""
    if urlsplit(url).hostname != "www.epdk.gov.tr":
        raise ReviewRequired(f"Yalnızca resmî EPDK alan adı desteklenir: {url}")
    req = Request(url, headers={"User-Agent": "Capstone-EV-Analytics/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        if urlsplit(resp.url).hostname != "www.epdk.gov.tr":
            raise ReviewRequired(f"Beklenmeyen EPDK yönlendirme alan adı: {resp.url}")
        data = resp.read(25_000_001)
    if len(data) > 25_000_000:
        raise ReviewRequired(f"EPDK PDF boyut sınırını (25 MB) aştı: {url}")
    if not data.startswith(b"%PDF-"):
        raise ReviewRequired(f"EPDK indirilen içerik PDF değil: {url}")
    return data, hashlib.sha256(data).hexdigest()


def validate_epdk_record(
    record: Dict[str, Any],
    power_unit: str = "MW",
    energy_unit: str = "MWh",
    max_month: Optional[str] = None,
) -> None:
    """Strictly validates date, physical units (MW/MWh), AC+DC reconciliation, and provenance."""
    month = str(record.get("month", ""))
    if not _MONTH_RE.fullmatch(month) or month < "2025-01":
        raise ReviewRequired(f"Geçersiz veya kapsam dışı EPDK rapor ayı: {month}")
    limit_month = max_month or datetime.now(timezone.utc).strftime("%Y-%m")
    if month > limit_month:
        raise ReviewRequired(f"Gelecek tarihli EPDK ayı reddedildi: {month} > {limit_month}")

    if power_unit != "MW":
        raise ReviewRequired(f"Desteklenmeyen güç birimi (yalnızca MW kabul edilir): {power_unit}")
    if energy_unit != "MWh":
        raise ReviewRequired(f"Desteklenmeyen tüketim birimi (yalnızca MWh kabul edilir): {energy_unit}")

    for field in ("ev_stock", "sockets", "ac", "dc", "power_mw"):
        val = record.get(field)
        if val is None or isinstance(val, bool) or val <= 0:
            raise ReviewRequired(f"Eksik veya pozitif olmayan EPDK alanı: {field}={val}")
    if int(record["ac"]) + int(record["dc"]) != int(record["sockets"]):
        raise ReviewRequired(
            f"AC + DC toplamı soket sayısına eşit değil ({month}): {record['ac']} + {record['dc']} != {record['sockets']}"
        )
    if record.get("energy_mwh") is not None and (isinstance(record["energy_mwh"], bool) or record["energy_mwh"] <= 0):
        raise ReviewRequired(f"Geçersiz enerji tüketimi (MWh): {record.get('energy_mwh')}")
    for prov in ("source_report", "source_url", "source_sha256", "source_pages"):
        if not record.get(prov):
            raise ReviewRequired(f"Eksik kaynak kanıtı alanı: {prov}")


def extract_epdk_observations(
    pdf_bytes: bytes,
    report_period: str,
    source_url: str,
    max_month: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Extracts validated monthly series from an EPDK PDF, checking cover period and MW/MWh units."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ReviewRequired("EPDK girdisi geçerli PDF değil.")
    if not _MONTH_RE.fullmatch(report_period):
        raise ReviewRequired(f"Geçersiz EPDK rapor dönemi: {report_period}")

    try:
        try:
            import pymupdf as fitz  # PyMuPDF >= 1.24
        except ImportError:
            import fitz  # PyMuPDF legacy alias
    except ImportError as exc:
        raise RuntimeError("EPDK PDF ayrıştırması için PyMuPDF (pymupdf) paketi gereklidir.") from exc

    digest = hashlib.sha256(pdf_bytes).hexdigest()
    year, month_num = map(int, report_period.split("-"))
    month_full, month_short = TR_MONTH_NAMES[month_num]
    expected_cover = f"{month_full} {year}"
    end_label = f"{month_short}.{str(year)[2:]}"

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        pages = [p.get_text() for p in doc]

    if not pages or expected_cover not in " ".join(pages[0].split()):
        raise ReviewRequired(f"EPDK kapak dönemi beklenen '{expected_cover}' ile uyuşmuyor.")

    # Dynamically locate content pages (skip cover page 1 and table of contents page 2)
    stock_page = next(
        (i for i, t in enumerate(pages[2:], start=3) if "Elektrikli Araç Sayıları" in t or "Elektrikli Araç Sayısı" in t),
        None,
    )
    socket_page = next(
        (
            i
            for i, t in enumerate(pages[2:], start=3)
            if "Toplam Şarj Noktası (Soket) Sayısı" in t and "AC Şarj Noktası Sayısı" in t and "DC Şarj Noktası Sayısı" in t
        ),
        None,
    )
    power_page = next(
        (i for i, t in enumerate(pages[2:], start=3) if "Şarj İstasyonları Toplam Kurulu Gücü (MW)" in t),
        None,
    )
    energy_page = next(
        (i for i, t in enumerate(pages[2:], start=3) if "Toplam Elektrik Tüketimi (MWh)" in t),
        None,
    )

    if not all((stock_page, socket_page, power_page, energy_page)):
        raise ReviewRequired(
            f"EPDK rapor düzeni tanınmadı veya MW/MWh başlıkları eksik "
            f"(stock={stock_page}, socket={socket_page}, power={power_page}, energy={energy_page})."
        )

    stocks = _prefix_values(pages[stock_page - 1])
    s_text = pages[socket_page - 1]
    total = _prefix_values(s_text.split("Toplam Şarj Noktası (Soket) Sayısı")[0])
    ac = _prefix_values(s_text.split("Toplam Şarj Noktası (Soket) Sayısı")[1].split("AC Şarj Noktası Sayısı")[0])
    dc = _prefix_values(s_text.split("AC Şarj Noktası Sayısı")[1].split("DC Şarj Noktası Sayısı")[0])
    power = _prefix_values(pages[power_page - 1])

    e_text = pages[energy_page - 1]
    if end_label not in e_text:
        raise ReviewRequired(f"Enerji tüketimi (MWh) tablosunda beklenen dönem etiketi '{end_label}' bulunamadı.")
    tail = e_text.split(end_label, 1)[1]
    energy = [_parse_tr_number(t) for t in re.findall(_NUM_RE, tail)[:month_num]]
    if len(energy) != month_num or not all(v > 0 for v in energy):
        raise ReviewRequired(f"Beklenen {month_num} aylık MWh tüketim değeri doğrulanamadı.")

    records: List[Dict[str, Any]] = []
    for idx in range(13):
        month_str = _month_shift(report_period, idx - 12)
        if month_str < "2025-01":
            continue
        energy_val = None
        if month_str[:4] == report_period[:4]:
            m_idx = int(month_str[5:]) - 1
            if 0 <= m_idx < len(energy):
                energy_val = energy[m_idx]
        rec = {
            "month": month_str,
            "ev_stock": stocks[idx],
            "sockets": total[idx],
            "ac": ac[idx],
            "dc": dc[idx],
            "power_mw": power[idx],
            "energy_mwh": energy_val,
            "source_report": report_period,
            "source_url": source_url,
            "source_sha256": digest,
            "source_pages": {
                "ev_stock": stock_page,
                "sockets": socket_page,
                "ac": socket_page,
                "dc": socket_page,
                "power_mw": power_page,
                "energy_mwh": energy_page,
            },
            "geography": "TR",
            "scope": "commercial_charging_sockets",
            "ev_stock_source": "TÜİK, EPDK raporunda aktarılmıştır",
        }
        validate_epdk_record(rec, power_unit="MW", energy_unit="MWh", max_month=max_month)
        records.append(rec)
    return records


def merge_epdk_observations(
    existing: List[Dict[str, Any]],
    incoming: List[Dict[str, Any]],
    max_month: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """Merges validated EPDK monthly records; quarantines conflicting revisions and keeps prior data."""
    by_month: Dict[str, Dict[str, Any]] = {str(r["month"]): dict(r) for r in existing}
    review_items: List[Dict[str, Any]] = []
    added = 0
    stock_fields = ("ev_stock", "sockets", "ac", "dc", "power_mw")

    for rec in incoming:
        try:
            validate_epdk_record(rec, power_unit="MW", energy_unit="MWh", max_month=max_month)
        except ReviewRequired as exc:
            review_items.append({"source": "epdk", "reason": str(exc), "record": rec})
            continue

        month = str(rec["month"])
        if month not in by_month:
            if rec.get("energy_mwh") is None:
                review_items.append({
                    "source": "epdk",
                    "reason": f"Yeni EPDK ayı ({month}) için MWh enerji tüketimi eksik.",
                    "month": month,
                    "source_url": rec.get("source_url"),
                })
                continue
            by_month[month] = dict(rec)
            added += 1
            continue

        old = by_month[month]
        mismatches = [f for f in stock_fields if old.get(f) != rec.get(f)]
        if rec.get("energy_mwh") is not None and old.get("energy_mwh") is not None and old.get("energy_mwh") != rec.get("energy_mwh"):
            mismatches.append("energy_mwh")

        if mismatches:
            review_items.append({
                "source": "epdk",
                "reason": f"Mevcut ay ({month}) için uyuşmayan EPDK alanları ({', '.join(mismatches)}); eski kayıt korundu.",
                "month": month,
                "existing_sha256": old.get("source_sha256"),
                "incoming_sha256": rec.get("source_sha256"),
                "source_url": rec.get("source_url"),
            })

    merged = [by_month[k] for k in sorted(by_month.keys())]
    return merged, review_items, added
