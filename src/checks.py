"""Per-station temporal, physical-range, flatline, and step-spike quality checks."""

from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from config import CheckerConfig
from src.gps_checks import GpsClockShift


def fmt_ts(ts: pd.Timestamp) -> str:
    """Format timestamp consistently as YYYY-MM-DD HH:MM."""
    return ts.strftime("%Y-%m-%d %H:%M")


def merge_timestamps_to_periods(
    timestamps: pd.Series,
    interval_min: int = 10,
    max_gap_min: Optional[int] = None,
) -> List[Tuple[pd.Timestamp, pd.Timestamp, int]]:
    """Group timestamps into contiguous periods separated by > max_gap_min (default: interval_min)."""
    valid = pd.Series(pd.to_datetime(timestamps.dropna().unique())).sort_values().reset_index(drop=True)
    if valid.empty:
        return []

    gap = pd.Timedelta(minutes=max_gap_min if max_gap_min is not None else interval_min)
    groups = (valid.diff() > gap).cumsum()
    periods: List[Tuple[pd.Timestamp, pd.Timestamp, int]] = []
    for _, grp in valid.groupby(groups):
        periods.append((grp.iloc[0], grp.iloc[-1], int(len(grp))))
    return periods


def _in_clock_shift_window(
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    clock_shifts: List[GpsClockShift],
    tolerance_hours: int = 12,
) -> bool:
    """Check whether a timestamp window overlaps or sits adjacent to a GPS-confirmed clock shift."""
    tol = pd.Timedelta(hours=tolerance_hours)
    for cs in clock_shifts:
        if start_ts >= (cs.start_utc - tol) and end_ts <= (cs.end_utc + tol):
            return True
    return False


def check_duplicates_and_gaps(
    station_id: str,
    df: pd.DataFrame,
    network_start: pd.Timestamp,
    network_end: pd.Timestamp,
    cfg: CheckerConfig,
    clock_shifts: List[GpsClockShift],
) -> List[Dict[str, Any]]:
    """Detect duplicate rows/timestamps and missing telemetry intervals."""
    flags: List[Dict[str, Any]] = []
    valid_df = df.dropna(subset=["ts"]).copy()
    if valid_df.empty:
        return flags

    # 1. Exact duplicate rows (same timestamp AND identical sensor values)
    exact_dup_mask = valid_df.duplicated(subset=[c for c in valid_df.columns if c != "raw_timestamp_utc"], keep=False)
    if exact_dup_mask.any():
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(
            valid_df.loc[exact_dup_mask, "ts"], cfg.expected_interval_min
        ):
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "all",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "exact_duplicate_rows",
                    "action": "exclude",
                    "note": (
                        f"Confirmed: {cnt} timestamps appear twice with identical sensor values; "
                        f"keep first occurrence and exclude duplicate rows."
                    ),
                }
            )

    # 2. Conflicting duplicate timestamps (same timestamp, different sensor values)
    ts_dup_mask = valid_df["ts"].duplicated(keep=False) & ~exact_dup_mask
    if ts_dup_mask.any():
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(
            valid_df.loc[ts_dup_mask, "ts"], cfg.expected_interval_min
        ):
            if _in_clock_shift_window(start_ts, end_ts, clock_shifts):
                # Explained by GPS-verified clock shift; avoid redundant exclude flag
                continue
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "timestamp_utc",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "conflicting_duplicate_timestamps",
                    "action": "exclude",
                    "note": (
                        f"Suspicious: {cnt} duplicate timestamps with differing values and no GPS clock-shift match."
                    ),
                }
            )

    # 3. Missing 10-minute intervals relative to network span
    expected_idx = pd.date_range(network_start, network_end, freq=f"{cfg.expected_interval_min}min")
    missing_ts = expected_idx.difference(valid_df["ts"])
    if len(missing_ts) > 0:
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(
            pd.Series(missing_ts), cfg.expected_interval_min
        ):
            # If the station ended early purely due to a negative clock shift, skip redundant gap flag
            if clock_shifts and end_ts == network_end and _in_clock_shift_window(start_ts, end_ts, clock_shifts):
                continue
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "all",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "missing_telemetry_gap",
                    "action": "exclude",
                    "note": (
                        f"Confirmed gap: {cnt} consecutive {cfg.expected_interval_min}-min intervals missing "
                        f"({cnt * cfg.expected_interval_min / 60:.1f} hours); do not interpolate."
                    ),
                }
            )

    return flags


def check_physical_bounds_and_sentinels(
    station_id: str,
    df: pd.DataFrame,
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Check physical limits, sensor sentinel values, and tipping-bucket quantization."""
    flags: List[Dict[str, Any]] = []
    valid_df = df.dropna(subset=["ts"]).copy()
    if valid_df.empty:
        return flags

    # Temperature bounds / digital sensor sentinels (-40 C, +85 C)
    if "temp_c" in valid_df.columns:
        bad_temp = valid_df[(valid_df["temp_c"] < cfg.temp_min_c) | (valid_df["temp_c"] > cfg.temp_max_c)]
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(bad_temp["ts"], cfg.expected_interval_min):
            vals = bad_temp[(bad_temp["ts"] >= start_ts) & (bad_temp["ts"] <= end_ts)]["temp_c"].tolist()
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "temp_c",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "temp_sentinel_or_out_of_range",
                    "action": "exclude",
                    "note": (
                        f"Confirmed sensor fault: temp_c={vals} outside [{cfg.temp_min_c}, {cfg.temp_max_c}] C "
                        f"({cnt} record(s), consistent with digital sensor sentinel/error value)."
                    ),
                }
            )

    # Relative humidity bounds (0 - 100%); merge brief <=2h dips to 100% into one episode
    if "rh_pct" in valid_df.columns:
        bad_rh = valid_df[(valid_df["rh_pct"] < cfg.rh_min_pct) | (valid_df["rh_pct"] > cfg.rh_max_pct)]
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(
            bad_rh["ts"], cfg.expected_interval_min, max_gap_min=120
        ):
            sub = bad_rh[(bad_rh["ts"] >= start_ts) & (bad_rh["ts"] <= end_ts)]["rh_pct"]
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "rh_pct",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "rh_out_of_bounds",
                    "action": "exclude",
                    "note": (
                        f"Confirmed physical violation: {cnt} records with rh_pct in "
                        f"[{sub.min():.1f}%, {sub.max():.1f}%] (>100% saturation/drift)."
                    ),
                }
            )

    # Rain bounds (> 10 mm / 10 min or negative) and 0.2 mm tipping-bucket quantization
    if "rain_mm" in valid_df.columns:
        bad_rain = valid_df[(valid_df["rain_mm"] < cfg.rain_min_mm) | (valid_df["rain_mm"] > cfg.rain_max_10min_mm)]
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(bad_rain["ts"], cfg.expected_interval_min):
            sub = bad_rain[(bad_rain["ts"] >= start_ts) & (bad_rain["ts"] <= end_ts)]["rain_mm"]
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "rain_mm",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "rain_extreme_spike_or_artifact",
                    "action": "exclude",
                    "note": (
                        f"Confirmed anomaly: {cnt} intervals totaling {sub.sum():.1f} mm "
                        f"(max {sub.max():.1f} mm/10min > {cfg.rain_max_10min_mm} mm threshold)."
                    ),
                }
            )

        non_tip = valid_df[(valid_df["rain_mm"] > 0) & (np.round(valid_df["rain_mm"] / cfg.rain_tip_mm, 4) % 1 != 0)]
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(non_tip["ts"], cfg.expected_interval_min):
            flags.append(
                {
                    "station_id": station_id,
                    "channel": "rain_mm",
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": "rain_non_tip_increment",
                    "action": "keep",
                    "note": f"Uncertain: {cnt} records not a multiple of {cfg.rain_tip_mm} mm tipping bucket.",
                }
            )

    # Pressure, wind, and irradiance hard bounds
    bounds_checks = [
        ("pressure_hpa", cfg.pressure_min_hpa, cfg.pressure_max_hpa, "hPa"),
        ("wind_kmh", cfg.wind_min_kmh, cfg.wind_max_kmh, "km/h"),
        ("wind_dir_deg", cfg.wind_dir_min_deg, cfg.wind_dir_max_deg, "deg"),
        ("ghi_wm2", cfg.ghi_min_wm2, cfg.ghi_max_wm2, "W/m2"),
    ]
    for col, lo, hi, unit in bounds_checks:
        if col not in valid_df.columns:
            continue
        bad = valid_df[(valid_df[col] < lo) | (valid_df[col] > hi)]
        for start_ts, end_ts, cnt in merge_timestamps_to_periods(bad["ts"], cfg.expected_interval_min):
            flags.append(
                {
                    "station_id": station_id,
                    "channel": col,
                    "start_utc": fmt_ts(start_ts),
                    "end_utc": fmt_ts(end_ts),
                    "issue": f"{col}_out_of_bounds",
                    "action": "exclude",
                    "note": f"Confirmed: {cnt} records outside physical range [{lo}, {hi}] {unit}.",
                }
            )

    return flags


def check_flatlines(
    station_id: str,
    df: pd.DataFrame,
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Detect stuck/flatlined sensor readings lasting >= cfg.flatline_min_steps."""
    flags: List[Dict[str, Any]] = []
    valid_df = df.dropna(subset=["ts"]).copy()
    if valid_df.empty:
        return flags

    for col in ["temp_c", "rh_pct", "pressure_hpa", "wind_kmh", "ghi_wm2"]:
        if col not in valid_df.columns:
            continue
        series = valid_df[col]
        groups = (series != series.shift()).cumsum()
        runs = valid_df.groupby(groups).agg(
            val=(col, "first"),
            n=(col, "size"),
            start=("ts", "first"),
            end=("ts", "last"),
        )
        # Exclude normal nighttime zero irradiance and calm zero wind from flatline checks
        if col == "ghi_wm2":
            runs = runs[(runs["val"] > 0) & (runs["n"] >= cfg.flatline_min_steps)]
        elif col == "wind_kmh":
            runs = runs[(runs["val"] > 0) & (runs["n"] >= cfg.flatline_min_steps)]
        else:
            runs = runs[runs["n"] >= cfg.flatline_min_steps]

        for _, row in runs.iterrows():
            hours = row["n"] * cfg.expected_interval_min / 60.0
            flags.append(
                {
                    "station_id": station_id,
                    "channel": col,
                    "start_utc": fmt_ts(row["start"]),
                    "end_utc": fmt_ts(row["end"]),
                    "issue": "sensor_flatline",
                    "action": "exclude",
                    "note": (
                        f"Confirmed stuck sensor: {col} constant at {row['val']} for "
                        f"{int(row['n'])} consecutive intervals ({hours:.1f} hours)."
                    ),
                }
            )

    return flags
