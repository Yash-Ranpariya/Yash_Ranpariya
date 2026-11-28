"""Automated tests for the Aeron Weather Network data quality checker."""

from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from checker import run_checker
from config import CheckerConfig
from src.gps_checks import analyze_gps_station, nmea_coord_to_deg, verify_nmea_checksum


REQUIRED_COLUMNS = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
ALLOWED_ACTIONS = {"exclude", "correct", "keep"}


def _nmea_with_checksum(body: str) -> str:
    """Attach valid NMEA XOR checksum to a sentence body without leading $."""
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    return f"${body}*{calc:02X}"


def _make_valid_df(start: str = "2025-03-01 00:00", periods: int = 36, cold_temp: float = -18.5) -> pd.DataFrame:
    """Create a realistic synthetic 10-minute station DataFrame with no anomalies."""
    ts = pd.date_range(start, periods=periods, freq="10min")
    temps = [cold_temp + (i % 6) * 0.4 for i in range(periods)]
    rhs = [45.0 + (i % 5) * 2.0 for i in range(periods)]
    press = [830.0 + (i % 4) * 0.2 for i in range(periods)]
    winds = [0.0 if i == 0 else 5.0 + (i % 5) * 1.1 for i in range(periods)]
    dirs = [180 if i == 0 else (90 + i * 5) % 360 for i in range(periods)]
    rains = [0.0 for _ in range(periods)]
    ghis = [0.0 for _ in range(periods)]
    return pd.DataFrame(
        {
            "timestamp_utc": ts.strftime("%Y-%m-%d %H:%M"),
            "temp_c": temps,
            "rh_pct": rhs,
            "pressure_hpa": press,
            "wind_kmh": winds,
            "wind_dir_deg": dirs,
            "rain_mm": rains,
            "ghi_wm2": ghis,
        }
    )


def _write_synthetic_pack(
    root: Path,
    station_dfs: dict[str, pd.DataFrame],
    gps_lines: dict[str, list[str]] | None = None,
    include_stations_csv: bool = True,
    include_maint: bool = True,
) -> None:
    """Write a complete synthetic data pack into root."""
    (root / "data").mkdir(parents=True, exist_ok=True)
    for st, df in station_dfs.items():
        df.to_csv(root / "data" / f"{st}.csv", index=False)

    if include_stations_csv:
        rows = [
            {
                "station_id": st,
                "name": f"Station {st}",
                "lat": 40.0,
                "lon": -105.0,
                "elevation_m": 1600,
                "installed": "2023-01-01",
                "logger_interval_min": 10,
            }
            for st in sorted(station_dfs)
        ]
        pd.DataFrame(rows).to_csv(root / "stations.csv", index=False)

    if gps_lines is not None:
        (root / "gps").mkdir(parents=True, exist_ok=True)
        for st, lines in gps_lines.items():
            (root / "gps" / f"{st}.nmea").write_text("\n".join(lines) + "\n", encoding="utf-8")

    if include_maint:
        (root / "maintenance_log.md").write_text(
            "2025-03-01  S01  Routine check. All good.\n",
            encoding="utf-8",
        )


class TestWeatherQualityChecker(unittest.TestCase):
    def test_01_normal_valid_readings_produce_no_false_positives(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=36, cold_temp=-18.5)
            gps = [
                f"2025-03-01 00:00:01,{_nmea_with_checksum('GPRMC,000000.00,A,4000.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                f"2025-03-01 01:00:00,{_nmea_with_checksum('GPRMC,010000.00,A,4000.0010,N,10500.0010,W,0.0,0.0,010325,,,A')}",
            ]
            _write_synthetic_pack(pack_dir, {"S01": df}, gps_lines={"S01": gps})
            out_csv = Path(tmp) / "flags.csv"
            flags_df, _, _ = run_checker(pack_dir, output_csv=out_csv)

            self.assertTrue(out_csv.exists())
            self.assertEqual(list(flags_df.columns), REQUIRED_COLUMNS)
            self.assertEqual(len(flags_df), 0)

    def test_02_missing_data_gap_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=24)
            # Drop 6 consecutive rows in the middle (1 hour gap)
            df_gap = df.drop(index=range(6, 12)).reset_index(drop=True)
            _write_synthetic_pack(pack_dir, {"S01": df_gap})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            self.assertTrue((flags_df["issue"] == "missing_telemetry_gap").any())
            self.assertEqual(flags_df.loc[flags_df["issue"] == "missing_telemetry_gap", "action"].iloc[0], "exclude")

    def test_03_duplicate_timestamps_exact_and_conflicting(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=20)
            # Exact duplicate rows
            dup_exact = pd.concat([df, df.iloc[2:5]], ignore_index=True)
            # Conflicting duplicate timestamp (same ts, different temp_c)
            df2 = _make_valid_df(periods=20)
            conflict_row = df2.iloc[[10]].copy()
            conflict_row["temp_c"] = 9.9
            dup_conflict = pd.concat([df2, conflict_row], ignore_index=True)

            _write_synthetic_pack(pack_dir, {"S01": dup_exact, "S02": dup_conflict})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            s1_issues = set(flags_df[flags_df["station_id"] == "S01"]["issue"])
            s2_issues = set(flags_df[flags_df["station_id"] == "S02"]["issue"])
            self.assertIn("exact_duplicate_rows", s1_issues)
            self.assertIn("conflicting_duplicate_timestamps", s2_issues)

    def test_04_out_of_order_timestamps_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=18)
            shuffled = df.sample(frac=1.0, random_state=42).reset_index(drop=True)
            _write_synthetic_pack(pack_dir, {"S01": shuffled})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            self.assertEqual(len(flags_df), 0)

    def test_05_flatlined_sensor_detected_and_night_ghi_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=30)
            # 20 consecutive identical temp_c (>= 18 threshold); ghi_wm2=0 all night must NOT trigger
            df.loc[5:24, "temp_c"] = 6.5
            _write_synthetic_pack(pack_dir, {"S01": df})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            flat = flags_df[flags_df["issue"] == "sensor_flatline"]
            self.assertEqual(len(flat), 1)
            self.assertEqual(flat.iloc[0]["channel"], "temp_c")
            self.assertEqual(flat.iloc[0]["action"], "exclude")

    def test_06_extreme_readings_flagged_and_merged(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=24)
            df.loc[3, "temp_c"] = -40.0
            df.loc[15, "temp_c"] = 85.0
            df.loc[5:8, "rh_pct"] = 104.0
            df.loc[10:11, "rain_mm"] = 11.2
            _write_synthetic_pack(pack_dir, {"S01": df})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            issues = set(flags_df["issue"])
            self.assertIn("temp_sentinel_or_out_of_range", issues)
            self.assertIn("rh_out_of_bounds", issues)
            self.assertIn("rain_extreme_spike_or_artifact", issues)
            self.assertTrue(set(flags_df["action"]).issubset(ALLOWED_ACTIONS))

    def test_07_gps_parsing_clock_shift_and_location_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=18)
            # S01 shifted -6h in logger timestamps; S02 located ~11 km north of stations.csv (40.0 -> 40.1)
            gps = {
                "S01": [
                    f"2025-03-01 00:00:00,{_nmea_with_checksum('GPRMC,060000.00,A,4000.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                    f"2025-03-01 01:00:00,{_nmea_with_checksum('GPRMC,070000.00,A,4000.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                ],
                "S02": [
                    f"2025-03-01 00:00:00,{_nmea_with_checksum('GPRMC,000000.00,A,4006.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                    f"2025-03-01 01:00:00,{_nmea_with_checksum('GPRMC,010000.00,A,4006.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                ],
            }
            _write_synthetic_pack(pack_dir, {"S01": df, "S02": df.copy()}, gps_lines=gps)
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            s1 = flags_df[flags_df["station_id"] == "S01"]
            s2 = flags_df[flags_df["station_id"] == "S02"]
            self.assertEqual(s1.iloc[0]["issue"], "logger_clock_offset")
            self.assertEqual(s1.iloc[0]["action"], "correct")
            self.assertEqual(s2.iloc[0]["issue"], "gps_station_location_mismatch")
            self.assertEqual(s2.iloc[0]["action"], "keep")

    def test_08_malformed_gps_records_do_not_crash(self):
        self.assertFalse(verify_nmea_checksum("not_nmea"))
        self.assertIsNone(nmea_coord_to_deg("bad", "N"))

        with tempfile.TemporaryDirectory() as tmp:
            nmea_file = Path(tmp) / "S01.nmea"
            nmea_file.write_text(
                "\n".join(
                    [
                        "corrupt_line_without_comma",
                        "2025-03-01 00:00:00,$GPRMC,000000.00,A,4000.0000,N,10500.0000,W,0.0,0.0,010325,,,A*FF",  # bad checksum
                        f"2025-03-01 01:00:00,{_nmea_with_checksum('GPRMC,010000.00,V,,,,,0.0,0.0,010325,,,N')}",  # void fix
                        f"2025-03-01 02:00:00,{_nmea_with_checksum('GPRMC,020000.00,A,4000.0000,N,10500.0000,W,0.0,0.0,010325,,,A')}",
                    ]
                ),
                encoding="utf-8",
            )
            meta = pd.Series({"lat": 40.0, "lon": -105.0, "elevation_m": 1600})
            res = analyze_gps_station("S01", nmea_file, meta, CheckerConfig())
            self.assertEqual(res.summary["bad_checksums"], 1)
            self.assertEqual(res.summary["void_fixes"], 1)
            self.assertEqual(res.summary["valid_fixes"], 1)

    def test_09_missing_files_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "minimal_pack"
            df = _make_valid_df(periods=12)
            _write_synthetic_pack(
                pack_dir,
                {"S01": df},
                gps_lines=None,
                include_stations_csv=False,
                include_maint=False,
            )
            flags_df, pack, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")
            self.assertEqual(len(flags_df), 0)
            self.assertGreaterEqual(len(pack.load_warnings), 3)

        with self.assertRaises(FileNotFoundError):
            run_checker(Path("non_existent_folder_12345"))

    def test_10_to_14_cli_execution_custom_path_and_output_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_pack = Path(tmp) / "nested" / "custom_data_pack"
            work_dir = Path(tmp) / "run_cwd"
            work_dir.mkdir()

            df = _make_valid_df(periods=18)
            df.loc[4, "temp_c"] = 85.0
            _write_synthetic_pack(custom_pack, {"S01": df})

            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / "checker.py"), str(custom_pack)],
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            out_csv = work_dir / "flags.csv"
            self.assertTrue(out_csv.exists())

            out_df = pd.read_csv(out_csv)
            self.assertEqual(list(out_df.columns), REQUIRED_COLUMNS)
            self.assertGreaterEqual(len(out_df), 1)
            self.assertTrue(set(out_df["action"]).issubset(ALLOWED_ACTIONS))

    def test_15_uncertainty_and_false_positive_handling(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            df = _make_valid_df(periods=18, cold_temp=-20.0)
            # Non-tip increment (0.3 mm on a 0.2 mm bucket) should be marked 'keep' with 'Uncertain', not excluded
            df.loc[7, "rain_mm"] = 0.3
            _write_synthetic_pack(pack_dir, {"S01": df})
            flags_df, _, _ = run_checker(pack_dir, output_csv=Path(tmp) / "flags.csv")

            self.assertEqual(len(flags_df), 1)
            row = flags_df.iloc[0]
            self.assertEqual(row["issue"], "rain_non_tip_increment")
            self.assertEqual(row["action"], "keep")
            self.assertIn("Uncertain", row["note"])


if __name__ == "__main__":
    unittest.main()
