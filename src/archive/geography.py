"""
Province derivation.

The EPDK payload carries no province field. Every regional analysis the project
plans needs one, so it is derived here, once, and stored in the station
dimension rather than recomputed at read time.

Two methods, in order:

1. `address`  — the address ends with the province after the final "/".
                The candidate is accepted only if it matches one of the 81
                official provinces exactly, so a malformed address cannot
                invent a province.
2. `nearest`  — for the remainder, the province of the geographically nearest
                station resolved by method 1. Addresses that fail method 1 are
                parcel-style records whose province is absent from the text,
                but whose coordinates are present and correct.

Measured on the 2026-11-29 dimension of 17,288 stations: 17,277 by address and
11 by nearest neighbour, the furthest of those 3.94 km from its reference.

No external service, no network call and no district list is involved. District
is deliberately not derived: the text before the province is free-form and
cannot be validated without an authoritative district list, which the project
does not yet have a documented source for.

`province_source` is stored alongside the value so that any analysis can
exclude or weight the derived minority, and so a reader can tell a read value
from an inferred one.
"""

from typing import Optional, Tuple

import numpy as np
import pandas as pd

# The 81 provinces of Türkiye, upper-cased in Turkish. The address candidate is
# accepted only on an exact match against this set.
PROVINCES = frozenset(
    """
    ADANA ADIYAMAN AFYONKARAHİSAR AĞRI AKSARAY AMASYA ANKARA ANTALYA ARDAHAN
    ARTVİN AYDIN BALIKESİR BARTIN BATMAN BAYBURT BİLECİK BİNGÖL BİTLİS BOLU
    BURDUR BURSA ÇANAKKALE ÇANKIRI ÇORUM DENİZLİ DİYARBAKIR DÜZCE EDİRNE ELAZIĞ
    ERZİNCAN ERZURUM ESKİŞEHİR GAZİANTEP GİRESUN GÜMÜŞHANE HAKKARİ HATAY IĞDIR
    ISPARTA İSTANBUL İZMİR KAHRAMANMARAŞ KARABÜK KARAMAN KARS KASTAMONU KAYSERİ
    KİLİS KIRIKKALE KIRKLARELİ KIRŞEHİR KOCAELİ KONYA KÜTAHYA MALATYA MANİSA
    MARDİN MERSİN MUĞLA MUŞ NEVŞEHİR NİĞDE ORDU OSMANİYE RİZE SAKARYA SAMSUN
    ŞANLIURFA SİİRT SİNOP SİVAS ŞIRNAK TEKİRDAĞ TOKAT TRABZON TUNCELİ UŞAK VAN
    YALOVA YOZGAT ZONGULDAK
    """.split()
)

PROVINCE_COLUMNS = ["province", "province_source"]

# Turkish dotted and undotted letters are a common source of mismatch: a source
# that writes "KAYSERI" or "AFYONKARAHISAR" means the same province as the
# dotted spelling. Candidates are compared after folding these characters, but
# the canonical dotted spelling is always what gets stored.
_FOLD = str.maketrans(
    {
        "İ": "I", "I": "I", "ı": "I", "i": "I",
        "Ş": "S", "ş": "S",
        "Ğ": "G", "ğ": "G",
        "Ü": "U", "ü": "U",
        "Ö": "O", "ö": "O",
        "Ç": "C", "ç": "C",
    }
)


def _fold(text: str) -> str:
    """Returns a comparison key that ignores Turkish diacritic variants."""
    return text.translate(_FOLD).upper()


# Folded spelling -> canonical spelling. Built once; the assertion guards
# against two provinces collapsing onto the same key.
_BY_FOLDED = {_fold(name): name for name in PROVINCES}
assert len(_BY_FOLDED) == len(PROVINCES), "Province fold is ambiguous"

# If the address match fails for both more than this share of stations and more
# than this many of them, the address format has probably changed upstream.
# Deriving thousands of provinces from neighbours would hide that, so the build
# stops instead. Both conditions are required: a share alone misfires on small
# frames, and a count alone would misfire as the register grows.
MAX_UNMATCHED_SHARE = 0.05
MIN_UNMATCHED_TO_FAIL = 50

EARTH_RADIUS_KM = 6371.0


def normalise_candidate(address: object) -> Optional[str]:
    """Returns the upper-cased text after the final '/', or None when absent."""
    if not isinstance(address, str):
        return None
    if "/" not in address:
        return None
    candidate = address.rsplit("/", 1)[-1].strip().upper()
    return candidate or None


def province_from_address(address: object) -> Optional[str]:
    """
    Returns the province named by the address, or None when it names none.

    The returned value is always the canonical dotted spelling, whatever
    spelling the address used.
    """
    candidate = normalise_candidate(address)
    if candidate is None:
        return None
    return _BY_FOLDED.get(_fold(candidate))


def _haversine_km(point: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Great-circle distance in kilometres from one radian point to many."""
    dlat = others[:, 0] - point[0]
    dlon = others[:, 1] - point[1]
    inner = np.sin(dlat / 2.0) ** 2 + np.cos(point[0]) * np.cos(others[:, 0]) * np.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(inner, 0.0, 1.0)))


def nearest_province(
    latitude: float,
    longitude: float,
    known_coords: np.ndarray,
    known_provinces: np.ndarray,
) -> Tuple[Optional[str], Optional[float]]:
    """
    Returns the province of the nearest station with a known province.

    `known_coords` is an (n, 2) array of radians. Returns (None, None) when
    there is no reference to compare against or the coordinates are unusable.
    """
    if len(known_coords) == 0:
        return None, None
    if pd.isna(latitude) or pd.isna(longitude):
        return None, None

    point = np.radians(np.array([float(latitude), float(longitude)]))
    distances = _haversine_km(point, known_coords)
    index = int(distances.argmin())
    return str(known_provinces[index]), float(distances[index])


def add_province(stations: pd.DataFrame) -> pd.DataFrame:
    """
    Returns `stations` with `province` and `province_source` filled in.

    Expects one row per station with `address`, `latitude` and `longitude`.
    Raises ValueError when the share of addresses naming no province exceeds
    MAX_UNMATCHED_SHARE, which indicates an upstream format change rather than
    a handful of irregular records.
    """
    frame = stations.copy()
    if frame.empty:
        for column in PROVINCE_COLUMNS:
            frame[column] = pd.Series(dtype=object)
        return frame

    addresses = frame["address"] if "address" in frame.columns else pd.Series(index=frame.index, dtype=object)
    frame["province"] = addresses.map(province_from_address)
    frame["province_source"] = np.where(frame["province"].notna(), "address", None)

    unmatched = frame["province"].isna()
    unmatched_count = int(unmatched.sum())
    if unmatched_count == 0:
        return frame

    share = unmatched_count / len(frame)
    if share > MAX_UNMATCHED_SHARE and unmatched_count >= MIN_UNMATCHED_TO_FAIL:
        raise ValueError(
            f"{unmatched_count} of {len(frame)} addresses ({share:.1%}) name no known province; "
            "the upstream address format may have changed. Province not derived."
        )

    resolved = frame.loc[~unmatched & frame["latitude"].notna() & frame["longitude"].notna()]
    if resolved.empty:
        return frame

    known_coords = np.radians(resolved[["latitude", "longitude"]].to_numpy(dtype=float))
    known_provinces = resolved["province"].to_numpy()

    for index in frame.index[unmatched]:
        province, _ = nearest_province(
            frame.at[index, "latitude"],
            frame.at[index, "longitude"],
            known_coords,
            known_provinces,
        )
        if province is not None:
            frame.at[index, "province"] = province
            frame.at[index, "province_source"] = "nearest"

    return frame


def coverage(stations: pd.DataFrame) -> dict:
    """Returns how many stations were resolved by each method; for reporting."""
    if "province_source" not in stations.columns:
        return {"address": 0, "nearest": 0, "unresolved": len(stations)}
    counts = stations["province_source"].value_counts(dropna=False)
    return {
        "address": int(counts.get("address", 0)),
        "nearest": int(counts.get("nearest", 0)),
        "unresolved": int(stations["province"].isna().sum()),
    }
