"""Cross-station spatial/contextual analysis and maintenance-log evidence integration."""

from typing import Any, Dict, List
import numpy as np
import pandas as pd

from config import CheckerConfig
from src.checks import fmt_ts
from src.loader import MaintenanceEvent


def _std_pressure_hpa(elevation_m: float) -> float:
    """Standard ICAO barometric pressure (hPa) at a given elevation (m)."""
    return 1013.25 * (1.0 - 2.25577e-5 * elevation_m) ** 5.25588


def _build_aligned_panel(
    station_data: Dict[str, pd.DataFrame],
    column: str,
) -> pd.DataFrame:
    """Build a time-indexed DataFrame of one channel across all stations (deduped on ts)."""
    series_map: Dict[str, pd.Series] = {}
    for st, df in sorted(station_data.items()):
        if column not in df.columns:
            continue
        sub = df.dropna(subset=["ts"]).drop_duplicates(subset=["ts"], keep="first").set_index("ts")
        series_map[st] = sub[column]
    if not series_map:
        return pd.DataFrame()
    return pd.DataFrame(series_map).sort_index()


def check_pressure_calibration_shifts(
    station_data: Dict[str, pd.DataFrame],
    stations_meta: pd.DataFrame,
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Detect sustained barometric pressure offsets using elevation-adjusted peer comparison."""
    flags: List[Dict[str, Any]] = []
    if stations_meta.empty or "elevation_m" not in stations_meta.columns:
        return flags

    panel = _build_aligned_panel(station_data, "pressure_hpa")
    if panel.shape[1] < 3:
        return flags

    # Subtract standard elevation pressure so all stations are on a comparable baseline
    residuals = pd.DataFrame(index=panel.index)
    for st in panel.columns:
        if st in stations_meta.index and pd.notna(stations_meta.loc[st, "elevation_m"]):
            p_std = _std_pressure_hpa(float(stations_meta.loc[st, "elevation_m"]))
            residuals[st] = panel[st] - p_std

    if residuals.shape[1] < 3:
        return flags

    net_median = residuals.median(axis=1)

    for st in residuals.columns:
        # Compare station residual to leave-one-out peer median
        peers = residuals.drop(columns=[st]).median(axis=1)
        rel = (residuals[st] - peers).dropna()
        if len(rel) < cfg.pressure_shift_min_steps * 2:
            continue

        # Look for a sharp single-step jump in station-minus-peer residual
        step_diff = rel.diff().abs()
        big_steps = step_diff[step_diff >= cfg.step_pressure_hpa]
        for jump_ts in big_steps.index:
            before = rel.loc[rel.index < jump_ts]
            after = rel.loc[rel.index >= jump_ts]
            if len(before) < cfg.pressure_shift_min_steps or len(after) < cfg.pressure_shift_min_steps:
                continue

            before_med = float(before.median())
            after_med = float(after.median())
            shift_hpa = after_med - before_med
            if abs(shift_hpa) >= cfg.pressure_shift_threshold_hpa:
                # Reproducible offset rounded to 0.1 hPa
                corr_hpa = round(-shift_hpa, 1)
                flags.append(
                    {
                        "station_id": st,
                        "channel": "pressure_hpa",
                        "start_utc": fmt_ts(jump_ts),
                        "end_utc": fmt_ts(rel.index.max()),
                        "issue": "pressure_calibration_offset",
                        "action": "correct",
                        "note": (
                            f"Confirmed via elevation-adjusted peer comparison: sustained {shift_hpa:+.1f} hPa "
                            f"step shift at {fmt_ts(jump_ts)} (before median residual {before_med:+.2f} hPa, "
                            f"after {after_med:+.2f} hPa); apply reproducible offset {corr_hpa:+.1f} hPa."
                        ),
                    }
                )
                break  # One shift flag per station regime change

    return flags


def check_wind_scaling_shifts(
    station_data: Dict[str, pd.DataFrame],
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Detect sustained anemometer scaling drops relative to peer network wind speeds."""
    flags: List[Dict[str, Any]] = []
    panel = _build_aligned_panel(station_data, "wind_kmh")
    if panel.shape[1] < 3 or len(panel) < cfg.wind_ratio_min_steps * 2:
        return flags

    for st in panel.columns:
        peers_mean = panel.drop(columns=[st]).median(axis=1)
        roll_st = panel[st].rolling(cfg.wind_ratio_min_steps, min_periods=cfg.wind_ratio_min_steps // 2).mean()
        roll_peer = peers_mean.rolling(cfg.wind_ratio_min_steps, min_periods=cfg.wind_ratio_min_steps // 2).mean()

        valid = (roll_peer > 2.0) & roll_st.notna() & roll_peer.notna()
        ratio = (roll_st / roll_peer).where(valid).dropna()
        if ratio.empty:
            continue

        # Baseline = first 7 days (1008 steps) median ratio
        baseline_end = panel.index.min() + pd.Timedelta(days=7)
        base_ratio = ratio.loc[ratio.index <= baseline_end]
        if base_ratio.empty:
            continue
        base_med = float(base_ratio.median())
        if base_med <= 0.4:
            continue

        low_mask = ratio < (base_med * cfg.wind_ratio_low_threshold)
        if not low_mask.any():
            continue

        # Find first sustained drop start
        low_groups = (low_mask != low_mask.shift()).cumsum()
        for _, grp in ratio[low_mask].groupby(low_groups[low_mask]):
            if len(grp) < cfg.wind_ratio_min_steps:
                continue
            # Refine start backwards to the day when daily ratio first dropped
            drop_start = grp.index.min() - pd.Timedelta(hours=24)
            drop_start = max(drop_start, panel.index.min())
            after_med = float(grp.median())
            flags.append(
                {
                    "station_id": st,
                    "channel": "wind_kmh",
                    "start_utc": fmt_ts(drop_start),
                    "end_utc": fmt_ts(panel.index.max()),
                    "issue": "anemometer_scaling_mismatch",
                    "action": "exclude",
                    "note": (
                        f"Confirmed via peer wind comparison: station/network wind ratio dropped from "
                        f"{base_med:.2f}x to {after_med:.2f}x ({after_med / base_med * 100:.0f}% of baseline). "
                        f"Uncalibrated scaling factor unknown — exclude until sensor constant is verified."
                    ),
                }
            )
            break

    return flags


def check_rain_blockages(
    station_data: Dict[str, pd.DataFrame],
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Detect prolonged zero-rain periods while multiple peer stations record substantial rain."""
    flags: List[Dict[str, Any]] = []
    panel = _build_aligned_panel(station_data, "rain_mm")
    if panel.shape[1] < (cfg.rain_dry_min_peers + 1):
        return flags

    for st in panel.columns:
        s = panel[st].dropna()
        if s.empty:
            continue
        is_zero = s == 0.0
        groups = (is_zero != is_zero.shift()).cumsum()
        for _, grp in s[is_zero].groupby(groups[is_zero]):
            if len(grp) < cfg.rain_dry_min_steps:
                continue
            start_ts, end_ts = grp.index.min(), grp.index.max()
            peer_totals = panel.drop(columns=[st]).loc[start_ts:end_ts].sum()
            wet_peers = peer_totals[peer_totals >= cfg.rain_dry_peer_min_mm]
            if len(wet_peers) >= cfg.rain_dry_min_peers:
                days = (end_ts - start_ts).total_seconds() / 86400.0
                flags.append(
                    {
                        "station_id": st,
                        "channel": "rain_mm",
                        "start_utc": fmt_ts(start_ts),
                        "end_utc": fmt_ts(end_ts),
                        "issue": "rain_gauge_blockage_suspected",
                        "action": "exclude",
                        "note": (
                            f"Suspected funnel blockage: 0.0 mm recorded for {days:.1f} days while "
                            f"{len(wet_peers)} peer stations recorded {wet_peers.min():.1f}-{wet_peers.max():.1f} mm."
                        ),
                    }
                )

    return flags


def attach_maintenance_evidence(
    flags: List[Dict[str, Any]],
    maintenance_events: List[MaintenanceEvent],
    cfg: CheckerConfig,
) -> List[Dict[str, Any]]:
    """Attach matching maintenance_log.md notes as supporting evidence to flags."""
    if not maintenance_events:
        return flags

    window = pd.Timedelta(hours=cfg.maint_match_window_hours)
    for flag in flags:
        if flag.get("channel") == "metadata":
            continue
        st = flag["station_id"]
        start_ts = pd.to_datetime(flag["start_utc"], errors="coerce")
        end_ts = pd.to_datetime(flag["end_utc"], errors="coerce")
        if pd.isna(start_ts) or pd.isna(end_ts):
            continue

        matched_notes: List[str] = []
        for ev in maintenance_events:
            if ev.station_id != st:
                continue
            ev_start = ev.date
            ev_end = ev.date + pd.Timedelta(hours=23, minutes=59)
            if (ev_end >= start_ts - window) and (ev_start <= end_ts + window):
                matched_notes.append(f"[Maint {ev.date.strftime('%Y-%m-%d')}]: {ev.note}")

        if matched_notes:
            flag["note"] = f"{flag['note']} | {' ; '.join(matched_notes)}"

    return flags


def finalize_flags_dataframe(flags: List[Dict[str, Any]]) -> pd.DataFrame:
    """Convert flag dicts into a deduplicated, sorted DataFrame with required schema."""
    columns = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
    if not flags:
        return pd.DataFrame(columns=columns)

    # Collapse sensor_flatline flags that are already fully enclosed by an exclude flag on the same channel
    kept: List[Dict[str, Any]] = []
    for f in flags:
        if f["issue"] == "sensor_flatline":
            f_start = pd.to_datetime(f["start_utc"], errors="coerce")
            f_end = pd.to_datetime(f["end_utc"], errors="coerce")
            enclosed = False
            for other in flags:
                if (
                    other is not f
                    and other["station_id"] == f["station_id"]
                    and other["channel"] == f["channel"]
                    and other["action"] == "exclude"
                    and other["issue"] != "sensor_flatline"
                ):
                    o_start = pd.to_datetime(other["start_utc"], errors="coerce")
                    o_end = pd.to_datetime(other["end_utc"], errors="coerce")
                    if pd.notna(f_start) and pd.notna(o_start) and o_start <= f_start and f_end <= o_end:
                        other["note"] = f"{other['note']} ; Also flatlined ({f['start_utc']}..{f['end_utc']})"
                        enclosed = True
                        break
            if enclosed:
                continue
        kept.append(f)

    df = pd.DataFrame(kept)[columns].drop_duplicates(
        subset=["station_id", "channel", "start_utc", "end_utc", "issue"]
    )
    return df.sort_values(["station_id", "start_utc", "channel", "issue"]).reset_index(drop=True)
