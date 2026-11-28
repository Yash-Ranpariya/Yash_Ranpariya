Full Name: Yash Ranpariya
Email: yashranpariya32@gmail.com
Video: [My video link]
Run: python checker.py input_data

# Aeron Weather Network — Data Quality Checker

## Project Purpose
A modular, reusable Python data quality auditing tool built for the **Ridgeline Schools Weather Network** (8 automatic weather stations, 6 weeks of 10-minute observations, hourly GPS NMEA logs, station metadata, and volunteer maintenance notes). It detects genuine sensor, telemetry, and clock faults while avoiding false positives on real mountain weather, and produces actionable outputs for both engineers (`flags.csv`) and non-technical coordinators (`report.html`).

---

## Project Folder Structure
```text
aeron-weather-network/
├── input_data/                # Read-only data pack (excluded from GitHub via .gitignore)
│   ├── stations.csv
│   ├── maintenance_log.md
│   ├── data/S01.csv ... S08.csv
│   └── gps/S01.nmea ... S08.nmea
├── src/
│   ├── __init__.py
│   ├── loader.py              # Dynamic loader for CSV, NMEA, metadata, and maintenance log
│   ├── gps_checks.py          # NMEA checksum, UTC clock offset, and coordinate checks
│   ├── checks.py              # Per-station duplicates, gaps, bounds, sentinels, flatlines
│   ├── analysis.py            # Cross-station pressure/wind/rain checks & maintenance linking
│   └── report_generator.py    # 2-page A4 printable HTML coordinator report generator
├── tests/
│   └── test_checker.py        # 11 automated unit & integration tests (synthetic fixtures)
├── checker.py                 # CLI entry point
├── config.py                  # Configurable, documented thresholds
├── flags.csv                  # Validated issue-period flags output
├── report.html                # Coordinator-friendly A4 2-page HTML report
├── DECISIONS.md               # Field visit, uncertainty, scaling, and solar-noon notes
├── requirements.txt           # Actual Python package dependencies
└── .gitignore                 # Protects input_data/, caches, venvs, and temp/test files
```

---

## What the Checker Does
1. **Loads any data pack dynamically** from a CLI path without modifying any input files.
2. **Validates GPS NMEA logs** (`$GPRMC`, `$GPGGA`) to verify logger clock alignment against GPS UTC and station coordinates against `stations.csv`.
3. **Runs per-station quality checks** and merges consecutive faulty intervals into single issue periods (`start_utc` to `end_utc`).
4. **Runs cross-station contextual checks** using elevation-adjusted barometric pressure, peer wind ratios, and peer rainfall totals.
5. **Attaches maintenance-log evidence** from `maintenance_log.md` to matching flags.
6. **Outputs `flags.csv` and `report.html`** in the current working directory.

---

## What Each Check Does
- **GPS NMEA Check (`src/gps_checks.py`):** Verifies `*HH` XOR checksums, ignores void (`V`) fixes, flags sustained logger-vs-UTC clock offsets (`> 60 s`, e.g., S06 `-6 h` shift -> `correct`), and flags coordinate mismatches (`> 100 m`, e.g., S05 `20.45 km` typo -> `keep`).
- **Duplicates & Gaps (`src/checks.py`):** Flags exact duplicate rows (e.g., S08 Apr 5 -> `exclude`), conflicting duplicate timestamps, and missing 10-minute telemetry intervals (e.g., S08 Mar 16–18 SIM outage -> `exclude`).
- **Physical Bounds & Sentinels (`src/checks.py`):** Flags out-of-range temperature sentinels (`-40 °C`, `+85 °C` at S03 -> `exclude`), relative humidity `> 100%` (S05 Mar 7–11 merged with a 2-hour gap window -> `exclude`), extreme 10-min rain spikes (`> 10 mm` at S04 Apr 2 -> `exclude`), and non-tipping-bucket increments (`keep` as uncertain).
- **Flatline / Stuck Sensor (`src/checks.py`):** Flags `>= 18` consecutive identical readings (`3 hours`) on active sensors (e.g., S03 80.2 h `temp_c = 6.5 °C` -> `exclude`), while ignoring normal nighttime `ghi_wm2 == 0` and calm `wind_kmh == 0`.
- **Pressure Calibration Shift (`src/analysis.py`):** Compares elevation-adjusted station pressure against peer stations; flags sustained `>= 3.0 hPa` step offsets (S02 `+6.5 hPa` after Mar 21 board swap -> `correct`).
- **Anemometer Scaling Mismatch (`src/analysis.py`):** Compares 48-hour rolling wind speed against peer median; flags sustained `< 0.5×` drops (S07 `~0.27×` after Mar 26 spare anemometer -> `exclude`).
- **Rain Gauge Blockage (`src/analysis.py`):** Flags `>= 7 days` of `0.0 mm` rain when `>= 3` peers record `>= 10 mm` (S04 Mar 23–Apr 2 -> `exclude`).

---

## Installation
```bash
pip install -r requirements.txt
```

## How to Run the Checker
Pass the path to any data pack folder matching the expected format:
```bash
python checker.py input_data
```

## How `flags.csv` Is Generated
`checker.py` writes `flags.csv` into the **current working directory** with the required 7-column schema:
`station_id, channel, start_utc, end_utc, issue, action, note`
- Allowed `action` values are strictly `exclude`, `correct`, or `keep`.
- Contiguous anomalous timestamps are merged into one row per issue period, with supporting GPS/peer/maintenance evidence in `note`.

## How to Generate and View the Report
Running `python checker.py input_data` automatically generates `report.html` in the current working directory.
- Open `report.html` in Chrome or Edge.
- To export as a 2-page PDF: press `Ctrl+P`, select **A4**, **Default margins**, and enable **Background graphics**.

## How to Run Tests
```bash
python -m unittest discover -s tests -v
```
All 11 test cases use isolated temporary synthetic data packs (`tempfile.TemporaryDirectory`) and do not modify `input_data/`.

---

## Known Limitations & What Could Not Be Completed
- **Multi-station synthetic unit tests:** The 11 unit tests cover per-station, GPS, missing-file, uncertainty, and CLI checks; the 3 cross-station checks (pressure offset, wind scaling, rain blockage) were validated on `input_data` rather than multi-day multi-station synthetic test fixtures.
- **Unresolved ground-truth unknowns:** S07's replacement anemometer pulse-per-revolution constant is unknown (so wind after Mar 26 is excluded rather than corrected), and the exact onset hour of S04's rain funnel blockage between Mar 23 and Apr 2 remains uncertain without co-located manual/radar rain data.
- **Static regional bounds:** Thresholds in `config.py` are tuned for mid-latitude mountain-front spring conditions and would need localization for a 500-station continental deployment (see `DECISIONS.md`).
- **Pending personal links:** Replace `[My full name]`, `[My email]`, and `[My video link]` at the top of this file before final submission.

---

## How to Reproduce the Analysis
1. Place the `ridgeline_data_pack` contents into `input_data/`.
2. Install dependencies: `pip install -r requirements.txt`
3. Run the checker: `python checker.py input_data`
4. Run the test suite: `python -m unittest discover -s tests -v`
5. Inspect `flags.csv`, `report.html`, and `DECISIONS.md`.
