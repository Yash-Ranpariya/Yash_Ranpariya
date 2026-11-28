# Aeron Weather Network — Data Quality Checker

A modular, reusable Python data quality auditing tool for multi-station automatic weather networks (10-minute CSV observations, NMEA 0183 GPS logs, station metadata, and volunteer maintenance notes).

## Features
- **Dynamic Data Pack Loading:** Reads any data pack folder matching the standard layout (`stations.csv`, `data/*.csv`, `gps/*.nmea`, `maintenance_log.md`) without modifying input files.
- **GPS NMEA Validation:** Verifies XOR checksums, detects logger-vs-UTC clock shifts, and checks station coordinates against install-sheet metadata.
- **Sensor & Temporal Checks:** Detects exact/conflicting duplicates, missing telemetry gaps, physical range violations, digital sensor sentinels (`-40 °C`, `+85 °C`), and stuck/flatlined sensors, merging contiguous episodes cleanly.
- **Cross-Station Contextual Analysis:** Elevation-adjusted barometric pressure offset detection, peer wind-scaling ratio checks, rain-gauge blockage detection, and automatic maintenance-log evidence linking.
- **Outputs:** Generates `flags.csv` (strict schema: `station_id, channel, start_utc, end_utc, issue, action, note`) and a printable 2-page A4 `report.html` for non-technical coordinators.

## Project Structure
```text
aeron-weather-network/
├── config.py                  # Configurable, documented thresholds
├── checker.py                 # CLI entry point
├── src/
│   ├── loader.py              # Robust data pack loader
│   ├── gps_checks.py          # NMEA parsing, clock & coordinate checks
│   ├── checks.py              # Per-station temporal, range, flatline checks
│   ├── analysis.py            # Cross-station checks & maintenance linking
│   └── report_generator.py    # 2-page A4 HTML report generator
├── tests/
│   └── test_checker.py        # Automated unit & integration tests
├── DECISIONS.md               # Engineering decisions & threshold rationale
├── requirements.txt           # Python dependencies
└── .gitignore                 # Excludes input_data/ and build artifacts
```

## Setup
```bash
pip install -r requirements.txt
```

## Usage
Run the checker on a data pack directory (writes `flags.csv` and `report.html` into the current working directory):
```bash
python checker.py input_data
```

## Running Tests
```bash
python -m unittest discover -s tests -v
```
