"""GPS NMEA 0183 parsing, clock-offset detection, and station location validation."""

from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from config import CheckerConfig


@dataclass
class GpsClockShift:
    """Detected sustained offset between logger clock and GPS UTC."""

    station_id: str
    start_utc: pd.Timestamp
    end_utc: pd.Timestamp
    offset_seconds: float
    sample_count: int


@dataclass
class GpsStationResult:
    """Summary and flags produced by GPS validation for one station."""

    station_id: str
    flags: List[Dict[str, Any]]
    clock_shifts: List[GpsClockShift]
    summary: Dict[str, Any]


def verify_nmea_checksum(sentence: str) -> bool:
    """Verify standard NMEA 0183 XOR checksum (*HH)."""
    if not sentence.startswith("$") or "*" not in sentence:
        return False
    body, checksum = sentence[1:].split("*", 1)
    checksum = checksum.strip().upper()
    if len(checksum) != 2:
        return False
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    return f"{calc:02X}" == checksum


def nmea_coord_to_deg(value: str, hemi: str) -> Optional[float]:
    """Convert NMEA ddmm.mmmm / dddmm.mmmm coordinate to signed decimal degrees."""
    if not value or "." not in value or hemi not in ("N", "S", "E", "W"):
        return None
    try:
        dot_idx = value.index(".")
        deg = float(value[: dot_idx - 2])
        minutes = float(value[dot_idx - 2 :])
    except ValueError:
        return None
    decimal = deg + minutes / 60.0
    return -decimal if hemi in ("S", "W") else decimal


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 lat/lon points."""
    earth_radius_m = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _fmt_ts(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d %H:%M")


def analyze_gps_station(
    station_id: str,
    nmea_path: Optional[Path],
    station_meta: Optional[pd.Series],
    cfg: CheckerConfig,
) -> GpsStationResult:
    """Parse a station's NMEA file and validate clock alignment and coordinates."""
    flags: List[Dict[str, Any]] = []
    clock_shifts: List[GpsClockShift] = []

    if nmea_path is None or not nmea_path.exists():
        return GpsStationResult(
            station_id=station_id,
            flags=[],
            clock_shifts=[],
            summary={"status": "missing_gps_file"},
        )

    bad_checksums = 0
    malformed_lines = 0
    void_fixes = 0
    valid_fixes = 0
    distances_m: List[float] = []
    gps_lats: List[float] = []
    gps_lons: List[float] = []
    altitudes_m: List[float] = []
    offset_records: List[Tuple[pd.Timestamp, float]] = []

    try:
        lines = nmea_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return GpsStationResult(
            station_id=station_id,
            flags=[],
            clock_shifts=[],
            summary={"status": "unreadable_gps_file"},
        )

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if "," not in line:
            malformed_lines += 1
            continue

        ts_str, sentence = line.split(",", 1)
        if not verify_nmea_checksum(sentence):
            bad_checksums += 1
            continue

        parts = sentence.split("*")[0].split(",")
        talker = parts[0]

        if talker == "$GPRMC" and len(parts) >= 10:
            status = parts[2]
            if status == "V":
                void_fixes += 1
                continue
            if status != "A":
                malformed_lines += 1
                continue

            lat = nmea_coord_to_deg(parts[3], parts[4])
            lon = nmea_coord_to_deg(parts[5], parts[6])
            if lat is None or lon is None:
                malformed_lines += 1
                continue

            valid_fixes += 1
            gps_lats.append(lat)
            gps_lons.append(lon)

            if station_meta is not None and pd.notna(station_meta.get("lat")) and pd.notna(station_meta.get("lon")):
                dist = haversine_m(float(station_meta["lat"]), float(station_meta["lon"]), lat, lon)
                distances_m.append(dist)

            try:
                logger_dt = pd.Timestamp(datetime.strptime(ts_str.strip(), "%Y-%m-%d %H:%M:%S"))
                gps_dt = pd.Timestamp(datetime.strptime(parts[9] + parts[1][:6], "%d%m%y%H%M%S"))
                offset_sec = (logger_dt - gps_dt).total_seconds()
                offset_records.append((logger_dt, offset_sec))
            except ValueError:
                malformed_lines += 1

        elif talker == "$GPGGA" and len(parts) >= 10:
            if parts[9]:
                try:
                    altitudes_m.append(float(parts[9]))
                except ValueError:
                    malformed_lines += 1

    # 1. Detect sustained clock offset periods
    if offset_records:
        off_df = pd.DataFrame(offset_records, columns=["logger_ts", "offset_sec"])
        off_df["is_shifted"] = off_df["offset_sec"].abs() > cfg.gps_clock_offset_max_sec
        off_df["grp"] = (off_df["is_shifted"] != off_df["is_shifted"].shift()).cumsum()

        for _, grp_df in off_df[off_df["is_shifted"]].groupby("grp"):
            if len(grp_df) < 2:
                continue
            med_offset = float(grp_df["offset_sec"].median())
            start_ts = grp_df["logger_ts"].min()
            end_ts = grp_df["logger_ts"].max()
            # Round to nearest minute for clean reporting (serial jitter is ~1-2 s)
            rounded_min = round(med_offset / 60.0)
            hours_str = f"{rounded_min / 60.0:+.2f}h"
            shift = GpsClockShift(
                station_id=station_id,
                start_utc=start_ts,
                end_utc=end_ts,
                offset_seconds=rounded_min * 60.0,
                sample_count=len(grp_df),
            )
            clock_shifts.append(shift)
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "timestamp_utc",
                    "start_utc": _fmt_ts(start_ts),
                    "end_utc": _fmt_ts(end_ts),
                    "issue": "logger_clock_offset",
                    "action": "correct",
                    "note": (
                        f"Confirmed via GPS $GPRMC: logger clock offset median {med_offset:+.0f}s "
                        f"({hours_str}) across {len(grp_df)} hourly fixes; shift timestamps by "
                        f"{-rounded_min / 60.0:+.2f}h to restore UTC."
                    ),
                }
            )

    # 2. Detect sustained station coordinate mismatch vs stations.csv
    med_dist = float(pd.Series(distances_m).median()) if distances_m else None
    if med_dist is not None and med_dist > cfg.gps_distance_max_m:
        med_lat = float(pd.Series(gps_lats).median())
        med_lon = float(pd.Series(gps_lons).median())
        meta_lat = float(station_meta["lat"])
        meta_lon = float(station_meta["lon"])
        flags.append(
            {
                "station_id": station_id,
                "channel": "metadata",
                "start_utc": _fmt_ts(offset_records[0][0]) if offset_records else "",
                "end_utc": _fmt_ts(offset_records[-1][0]) if offset_records else "",
                "issue": "gps_station_location_mismatch",
                "action": "keep",
                "note": (
                    f"Confirmed via {valid_fixes} valid GPS fixes: median position ({med_lat:.4f}, {med_lon:.4f}) "
                    f"is {med_dist:.0f} m ({med_dist / 1000:.2f} km) from stations.csv ({meta_lat:.4f}, {meta_lon:.4f}). "
                    f"Weather measurements remain valid; verify/update install-sheet coordinates."
                ),
            }
        )

    summary = {
        "status": "ok",
        "valid_fixes": valid_fixes,
        "void_fixes": void_fixes,
        "bad_checksums": bad_checksums,
        "malformed_lines": malformed_lines,
        "median_distance_m": round(med_dist, 1) if med_dist is not None else None,
        "median_altitude_m": round(float(pd.Series(altitudes_m).median()), 1) if altitudes_m else None,
        "clock_shift_count": len(clock_shifts),
    }

    return GpsStationResult(
        station_id=station_id,
        flags=flags,
        clock_shifts=clock_shifts,
        summary=summary,
    )
