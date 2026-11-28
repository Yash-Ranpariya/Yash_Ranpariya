"""CLI entry point for the Aeron Weather Network data quality checker."""

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List
import pandas as pd

from config import CheckerConfig, DEFAULT_CONFIG
from src.analysis import (
    attach_maintenance_evidence,
    check_pressure_calibration_shifts,
    check_rain_blockages,
    check_wind_scaling_shifts,
    finalize_flags_dataframe,
)
from src.checks import (
    check_duplicates_and_gaps,
    check_flatlines,
    check_physical_bounds_and_sentinels,
)
from src.gps_checks import analyze_gps_station
from src.loader import DataPack, load_data_pack
from src.report_generator import generate_html_report


def run_checker(
    data_pack_dir: str | Path,
    output_csv: str | Path = "flags.csv",
    cfg: CheckerConfig = DEFAULT_CONFIG,
) -> tuple[pd.DataFrame, DataPack, Dict[str, Dict[str, Any]]]:
    """Run all data quality checks on a data pack and write flags.csv."""
    pack = load_data_pack(data_pack_dir)
    all_flags: List[Dict[str, Any]] = []
    gps_summaries: Dict[str, Dict[str, Any]] = {}

    if not pack.station_data:
        flags_df = finalize_flags_dataframe([])
        flags_df.to_csv(output_csv, index=False)
        return flags_df, pack, gps_summaries

    # Determine overall network time span from loaded CSVs
    all_starts = [df["ts"].min() for df in pack.station_data.values() if df["ts"].notna().any()]
    all_ends = [df["ts"].max() for df in pack.station_data.values() if df["ts"].notna().any()]
    network_start = min(all_starts)
    network_end = max(all_ends)

    for station_id, df in sorted(pack.station_data.items()):
        meta = pack.stations.loc[station_id] if station_id in pack.stations.index else None
        nmea_path = pack.gps_files.get(station_id)

        gps_res = analyze_gps_station(station_id, nmea_path, meta, cfg)
        gps_summaries[station_id] = gps_res.summary
        all_flags.extend(gps_res.flags)

        all_flags.extend(
            check_duplicates_and_gaps(
                station_id, df, network_start, network_end, cfg, gps_res.clock_shifts
            )
        )
        all_flags.extend(check_physical_bounds_and_sentinels(station_id, df, cfg))
        all_flags.extend(check_flatlines(station_id, df, cfg))

    # Cross-station contextual checks
    all_flags.extend(check_pressure_calibration_shifts(pack.station_data, pack.stations, cfg))
    all_flags.extend(check_wind_scaling_shifts(pack.station_data, cfg))
    all_flags.extend(check_rain_blockages(pack.station_data, cfg))

    # Integrate maintenance log evidence
    all_flags = attach_maintenance_evidence(all_flags, pack.maintenance_events, cfg)

    flags_df = finalize_flags_dataframe(all_flags)
    flags_df.to_csv(output_csv, index=False)
    return flags_df, pack, gps_summaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run weather station network data quality checks and generate flags.csv."
    )
    parser.add_argument(
        "data_pack",
        help="Path to the data pack directory (e.g., input_data)",
    )
    args = parser.parse_args(argv)

    output_path = Path.cwd() / "flags.csv"
    report_path = Path.cwd() / "report.html"
    try:
        flags_df, pack, gps_summaries = run_checker(args.data_pack, output_csv=output_path)
        generate_html_report(pack, flags_df, gps_summaries, output_path=report_path)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if pack.load_warnings:
        print("Load warnings:")
        for w in pack.load_warnings:
            print(f"  - {w}")

    print(f"Checked {len(pack.station_data)} stations. Wrote {len(flags_df)} flags to {output_path} and {report_path}.")
    if not flags_df.empty:
        print(flags_df[["station_id", "channel", "start_utc", "end_utc", "issue", "action"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
