# Engineering & Field Decisions — Ridgeline Weather Network

This document records the field prioritization, uncertainty analysis, tool/implementation lessons, scaling strategy, and first-principles solar verification for the Aeron Systems data quality assignment.

---

## 1. The Visit (1-Hour Technician Allocation)

**Decision:** Prioritize **S07 (Riverbend Farm)** for the single 1-hour on-site technician visit ahead of S02 (North Mesa School).

- **Why S07 over S02:** S02 exhibits a constant static offset of `+6.5 hPa` on its replacement pressure board; because the bias is uniform against elevation-adjusted peers (`S03`), it can be corrected in post-processing (`pressure - 6.5 hPa`) with no permanent data loss. By contrast, S07 received an uncontrolled, different-brand anemometer swap on March 26 whose output is dampened to `~27%` (`0.27×`) of peer stations. Without the new sensor's pulse-per-revolution constant or wiring pinout, S07's wind record is mathematically unrecoverable in post-processing.
- **1-Hour On-Site Execution Plan:**
  1. Inspect the replacement anemometer model, manufacturer specifications, and logger port wiring.
  2. Reconfigure the logger firmware with the verified pulse-per-revolution scaling multiplier.
  3. Validate live wind speed accuracy against a calibrated handheld reference anemometer.

---

## 2. The Least Certain Call (`flags.csv` Uncertainty Analysis)

**Decision:** The **S04 (Foothills Community Garden) rain gauge blockage onset (`2025-03-23 06:00` to `2025-04-02 16:00`, `exclude`)** carries the highest uncertainty in `flags.csv`.

- **Supporting Evidence:** S04 recorded `0.0 mm` for over 10 days while adjacent S02 recorded `43.8 mm`, and on April 2 a volunteer confirmed the funnel was clogged with leaves and a bird nest (producing a `33.4 mm` cleaning dump at `16:10–16:30 UTC`).
- **Opposing Evidence:** While physical blockage on April 2 is certain, pinpointing the exact hour occlusion began on March 23 is speculative—the initial dry hours could reflect genuine localized dry weather rather than immediate 100% clogging. (In contrast, S02's `+6.5 hPa` step jump is bounded within `±0.5–1.0 hPa` against S03.)
- **Single Additional Information Needed:** A co-located manual rain gauge daily total—or third-party NEXRAD radar accumulation—for **March 23–25** to confirm whether precipitation actually fell at S04's coordinates during the start of the flagged window.

---

## 3. Where the AI Was Wrong (Verified Implementation & Tooling Errors)

1. **Fragmented Flag Merging (`checker.py` v1):** The initial boundary check generated `28` fragmented `rh_out_of_bounds` rows plus a duplicate `sensor_flatline` row (`43` total flags) for a single humidity episode at S05 because brief dips back to `100%` broke contiguous interval grouping. Caught by inspecting `flags.csv` and fixed with a 2-hour merge window and enclosed-flatline collapsing (`14` consolidated flags).
2. **PowerShell `Expand-Archive` Silent Failure:** Archive extraction failed under `Expand-Archive` due to a non-interactive console `Write-Progress` error (`0x5`), leaving `input_data/` empty. Caught via `Get-ChildItem` verification and resolved using .NET `System.IO.Compression.ZipFile.ExtractToDirectory`.
3. **PowerShell `&&` Operator Error:** Chaining commands with `&&` failed in Windows PowerShell 5.1; corrected by switching to `;` with `$LASTEXITCODE` checks.

---

## 4. Next Year: Scaling Unattended to 500 Stations

- **What Should Change:** Replace all-pairs comparisons with **$k$-nearest neighbor ($k$-NN) spatial clustering** bounded by elevation bands; parallelize CSV/NMEA ingestion across multicore workers; attach quantitative confidence/severity scores to every flag.
- **What Should Be Dropped:** Remove hardcoded regional thresholds (such as fixed `-35 °C` temperature limits or static UTC night hours) and replace them with **astronomical ephemeris sunrise/sunset calculations** per station coordinate plus elevation-adjusted local climatology.
- **What Should Never Be Fully Automated:** Destructive or mutating actions—permanent station exclusion/decommissioning or silent empirical calibration shifts (e.g., S02 pressure or S07 wind scaling)—must open maintenance/review tickets for human sign-off rather than auto-mutating authoritative records.

---

## 5. By Hand: Solar Noon & Clock Verification (S04, 20 March 2025)

- **Coordinates:** S04 Longitude = `-105.146°` (`105.146° W`).
- **Longitude Offset:** Earth rotates `360° / 24 h = 15°/h` (`4 min/deg`):
  $$\frac{105.146^\circ}{15^\circ/\text{h}} \approx 7.0097\text{ h} \approx 7\text{h } 01\text{m behind UTC}$$
- **Equation of Time (EoT):** On March 20 (vernal equinox), EoT adds approximately `+7.5 minutes`.
- **Calculated Solar Noon (UTC):**
  $$12:00 + 7\text{h } 01\text{m} + 7.5\text{m} \approx \mathbf{19:08\text{ UTC}}$$
- **Relevance to Weather Data:** In `S04.csv` on `2025-03-20`, `ghi_wm2` peaks at `19:40 UTC` (`830 W/m²`, shifted slightly by 10-minute averaging and afternoon cloud dispersion), confirming S04's logger clock is aligned to UTC. By contrast, a desynchronized station like S06 (`-6 h` local drift) shifts its solar peak to `~13:00 UTC`, providing an independent physics-based clock check even without GPS.
