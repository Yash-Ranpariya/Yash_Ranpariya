"""Data pack loading utilities for weather CSVs, GPS NMEA logs, metadata, and maintenance notes."""

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple
import pandas as pd


@dataclass(frozen=True)
class MaintenanceEvent:
    """Single dated entry from maintenance_log.md."""

    date: pd.Timestamp
    station_id: str
    note: str


@dataclass
class DataPack:
    """Container for all loaded inputs from a weather network data pack."""

    root_dir: Path
    stations: pd.DataFrame
    station_data: Dict[str, pd.DataFrame]
    gps_files: Dict[str, Path]
    maintenance_events: List[MaintenanceEvent]
    load_warnings: List[str]


def load_stations(root_dir: Path, warnings: List[str]) -> pd.DataFrame:
    """Load stations.csv indexed by station_id, returning an empty DataFrame if missing."""
    stations_path = root_dir / "stations.csv"
    if not stations_path.exists():
        warnings.append(f"Missing metadata file: {stations_path}")
        return pd.DataFrame()

    try:
        df = pd.read_csv(stations_path)
    except Exception as exc:
        warnings.append(f"Failed to read {stations_path}: {exc}")
        return pd.DataFrame()

    if "station_id" not in df.columns:
        warnings.append("stations.csv is missing required 'station_id' column.")
        return pd.DataFrame()

    df["station_id"] = df["station_id"].astype(str).str.strip()
    return df.set_index("station_id")


def load_station_csvs(root_dir: Path, warnings: List[str]) -> Dict[str, pd.DataFrame]:
    """Dynamically load all station CSV files from data/*.csv with robust timestamp parsing."""
    data_dir = root_dir / "data"
    if not data_dir.exists():
        warnings.append(f"Missing data directory: {data_dir}")
        return {}

    station_data: Dict[str, pd.DataFrame] = {}
    for csv_path in sorted(data_dir.glob("*.csv")):
        station_id = csv_path.stem.strip()
        try:
            df = pd.read_csv(csv_path)
        except Exception as exc:
            warnings.append(f"Failed to read {csv_path.name}: {exc}")
            continue

        if df.empty or "timestamp_utc" not in df.columns:
            warnings.append(f"{csv_path.name} is empty or missing 'timestamp_utc'.")
            continue

        df["raw_timestamp_utc"] = df["timestamp_utc"].astype(str)
        df["ts"] = pd.to_datetime(df["timestamp_utc"], errors="coerce")
        bad_ts = int(df["ts"].isna().sum())
        if bad_ts > 0:
            warnings.append(f"{station_id}: {bad_ts} rows had unparseable timestamps.")

        numeric_cols = [
            "temp_c",
            "rh_pct",
            "pressure_hpa",
            "wind_kmh",
            "wind_dir_deg",
            "rain_mm",
            "ghi_wm2",
        ]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        station_data[station_id] = df

    return station_data


def load_gps_files(root_dir: Path, warnings: List[str]) -> Dict[str, Path]:
    """Discover all GPS NMEA files in gps/*.nmea."""
    gps_dir = root_dir / "gps"
    if not gps_dir.exists():
        warnings.append(f"Missing GPS directory: {gps_dir}")
        return {}

    return {p.stem.strip(): p for p in sorted(gps_dir.glob("*.nmea"))}


def load_maintenance_log(root_dir: Path, warnings: List[str]) -> List[MaintenanceEvent]:
    """Parse dated station notes from maintenance_log.md."""
    log_path = root_dir / "maintenance_log.md"
    if not log_path.exists():
        warnings.append(f"Missing maintenance log: {log_path}")
        return []

    events: List[MaintenanceEvent] = []
    pattern = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(S\d+)\s+(.+)$")
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        warnings.append(f"Failed to read {log_path.name}: {exc}")
        return []

    for line in lines:
        match = pattern.match(line.strip())
        if match:
            date_str, station_id, note = match.groups()
            ts = pd.to_datetime(date_str, errors="coerce")
            if pd.notna(ts):
                events.append(MaintenanceEvent(date=ts, station_id=station_id, note=note.strip()))

    return events


def load_data_pack(root_dir: str | Path) -> DataPack:
    """Load the complete data pack from a directory path without modifying any files."""
    root = Path(root_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Data pack directory not found: {root}")

    warnings: List[str] = []
    stations = load_stations(root, warnings)
    station_data = load_station_csvs(root, warnings)
    gps_files = load_gps_files(root, warnings)
    maintenance_events = load_maintenance_log(root, warnings)

    return DataPack(
        root_dir=root,
        stations=stations,
        station_data=station_data,
        gps_files=gps_files,
        maintenance_events=maintenance_events,
        load_warnings=warnings,
    )
