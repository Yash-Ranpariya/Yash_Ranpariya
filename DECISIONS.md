# Engineering & Data Quality Decisions

This document records the design choices, threshold justifications, uncertainty handling, and technician prioritization logic for the Ridgeline Weather Network data quality checker.

---

## 1. Core Principles
- **Evidence over assumptions:** No anomaly is flagged or corrected without physical, statistical, GPS, or maintenance-log evidence.
- **No silent modification of raw data:** `input_data/` is read-only. Outputs are written to `flags.csv` and `report.html` in the current working directory.
- **Period-level flagging:** Consecutive anomalous intervals are merged into issue periods (`start_utc` to `end_utc`) so coordinators and downstream pipelines receive actionable summaries rather than thousands of redundant rows.
- **Strict action semantics:**
  - `exclude`: Data is physically invalid, missing, duplicated, or uncalibrated with an unknown factor.
  - `correct`: Applied **only** when a deterministic, reproducible correction is supported by independent evidence.
  - `keep`: Observations are valid, or an issue is metadata-only / uncertain and does not invalidate the measurement.

---

## 2. Threshold Sources & Rationale (`config.py`)

| Parameter | Value | Source / Reasoning |
|---|---|---|
| `temp_min_c` / `temp_max_c` | `-35.0` / `45.0` °C | Colorado Front Range spring climatology. Digital sensors (e.g., DS18B20/I2C) emit `-40.0` or `+85.0` °C on bus/power faults; `-35 °C` preserves genuine cold snaps at `2,913 m` (`S01` reaches `-18.7 °C`). |
| `rh_min_pct` / `rh_max_pct` | `0.0` / `100.0` % | Physical definition of relative humidity. Sustained `101–105%` (`S05`) indicates sensor saturation/drift; brief `<= 2 h` dips to `100%` within a fault episode are merged into one period. |
| `rain_max_10min_mm` | `10.0` mm | `>10 mm` in 10 min (`>60 mm/h`) exceeds expected Front Range spring stratiform/convective rates and catches funnel-cleaning dumps (`S04`: `33.4 mm` in 30 min during Apr 2 maintenance). |
| `flatline_min_steps` | `18` (3 hours) | At 10-min resolution, natural `temp_c`, `rh_pct`, and `pressure_hpa` do not remain bit-identical for 3 consecutive hours. Nighttime `ghi_wm2 == 0` and calm `wind_kmh == 0` are excluded from flatline checks. |
| `gps_clock_offset_max_sec` | `60.0` s | Tolerates `1–2 s` NMEA serial logging jitter while immediately catching timezone/clock jumps (`S06`: `-21,600 s` / `-6.0 h`). |
| `gps_distance_max_m` | `100.0` m | Tolerates normal `5–15 m` horizontal GPS scatter while catching install-sheet errors (`S05`: `20,454 m` north). |
| `pressure_shift_threshold_hpa` | `3.0` hPa (24 h) | After subtracting standard ICAO elevation pressure $P(h) = 1013.25(1 - 2.25577\times 10^{-5}h)^{5.25588}$, peer stations track within `~1 hPa`. A `>3 hPa` sustained step (`S02`: `+6.5 hPa`) indicates an uncalibrated sensor swap. |
| `wind_ratio_low_threshold` | `0.50`× (48 h) | Rolling 48h station-to-network wind ratio below `50%` of baseline catches anemometer scaling mismatches (`S07`: `~0.27x`) without triggering on single-storm local gusts. |
| `rain_dry_min_steps` | `1008` (7 days) | `0.0 mm` for `>= 7 days` while `>= 3` peer stations record `>= 10 mm` flags probable funnel blockage (`S04` Mar 23–Apr 2). |

---

## 3. Justified Corrections vs. Exclusions vs. Kept Findings
- **Why `correct` for `S06` (`timestamp_utc`)?** GPS `$GPRMC` UTC fixes provide exact ground truth (`-21,600 s` / `-6.00 h` offset starting `2025-03-24 11:00` after a battery swap). Shifting timestamps by `+6.00 h` is 100% reproducible.
- **Why `correct` for `S02` (`pressure_hpa`)?** Maintenance log confirms an uncalibrated spare pressure board was installed on `2025-03-21` (~11:00 AM local = `17:20 UTC`). Elevation-adjusted comparison against `S03` shows a sharp, constant `+6.5 hPa` step (`before: -9.90 hPa`, `after: -3.40 hPa`). Subtracting `6.5 hPa` is reproducible, with `±0.5–1.0 hPa` residual uncertainty noted.
- **Why `exclude` (not `correct`) for `S07` (`wind_kmh`)?** A different-brand anemometer was installed on `2025-03-26`, dropping wind readings to `~0.27x` of peer stations. Because the new sensor's pulse-per-revolution constant is unknown, guessing a multiplier would invent data.
- **Why `keep` for `S05` (`metadata`)?** GPS shows `S05` is `20.45 km` north of `stations.csv` (`39.7539°N` vs. `39.57°N` — likely a transposed-digit typo). The meteorological readings themselves are valid.

---

## 4. False Positives Avoided
1. **`S01` (`2,913 m`) cold snaps (`-18.7 °C`) and `60.4 km/h` winds:** Valid high-elevation spring weather; preserved by setting `temp_min_c = -35.0 °C`.
2. **`S04` repainted post (`2025-03-15`):** Checked `S04 - S03` temperature before (`+0.27 °C`) and after (`+0.25 °C`); no radiation bias occurred.
3. **Dawn twilight `ghi_wm2` (`1–4 W/m²` at `11:00 UTC`):** `11:00 UTC` is `5:00 AM MDT` (near sunrise); not flagged as nighttime irradiance.
4. **`wind_kmh == 0` with `wind_dir_deg != 0`:** Normal vane behavior holding last heading at calm wind.

---

## 5. Technician Visit Priority
**Recommended #1 Visit: `S07` (Riverbend Farm)** — Ongoing, unrecoverable loss of wind data since `2025-03-26` due to an uncalibrated replacement anemometer of a different brand. Unlike `S02` (constant `+6.5 hPa` offset) or `S06` (`-6 h` GPS-verified clock shift), `S07` requires on-site inspection of the sensor model and logger pulse-scaling configuration.
