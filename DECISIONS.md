# Decisions & Notes — Ridgeline Weather Network

## 1. The Visit (1 Hour at One Station)

I would send the technician to **S07 (Riverbend Farm)** rather than **S02 (North Mesa School)**.

On March 26, a volunteer replaced S07's cracked anemometer with a spare unit from a different brand. Right after that swap, S07's wind speed dropped to about **27%** of what nearby stations (S08 and S03) were measuring. Because each anemometer brand converts spins to km/h differently, we cannot safely fix S07's numbers in software without knowing the new sensor's exact calibration factor. Every day we wait, we lose usable wind data.

S02 also has an ongoing issue—its spare pressure board reads **+6.8 hPa too high** since March 21—but that offset is steady, so we can simply subtract 6.8 hPa in our analysis for now.

**What the technician should do at S07:**
1. First, check the exact brand/model of the new anemometer and make sure the cable is wired properly into the logger port.
2. Update the logger's wind calibration setting to match the new sensor.
3. Spin-test it and compare the live reading against a handheld wind meter before leaving.

---

## 2. My Least Certain Call

The decision I am least sure about in `flags.csv` is the **start time of the S04 rain gauge blockage** (`2025-03-23 06:00` to `2025-04-02 16:00`, marked `exclude`).

- **Why it looks blocked:** S04 recorded **0.0 mm** of rain for more than 10 days while nearby S02 recorded **43.8 mm**. Then on April 2 at 10:00 AM local time, a volunteer cleaned leaves and a bird nest out of the funnel, and the bucket dumped **33.4 mm** in 30 minutes.
- **Why the start date is uncertain:** We know for sure the funnel was blocked by April 2, but we cannot tell the exact hour it got clogged. Maybe March 23–24 was actually dry at S04 and the leaves only blew in on March 26.
- **What would settle it:** One daily total from a simple manual rain gauge near S04 (or local radar rainfall data) for **March 23–25** would tell us whether rain actually fell there during those first few days.

---

## 3. Where the AI Was Wrong

1. **Splitting one humidity issue into 28 rows:** In the first version of `checker.py`, the code created **28 separate `rh_out_of_bounds` rows** (plus an overlapping flatline row, making 43 flags total) for S05's single humidity problem on March 7–11. When I inspected `flags.csv`, I saw the timestamps were all part of the same event—the sensor just briefly dipped back to `100%` for an hour here and there, which broke the grouping. We fixed it by merging gaps under 2 hours into one period (bringing `flags.csv` down to 14 clean rows).
2. **Inconsistent S02 pressure offset across outputs (documentation inconsistency):** Our final audit caught that `report.html` and `DECISIONS.md` initially stated `+6.5 hPa` / `-6.5 hPa` (from an earlier single-peer `S02` vs. `S03` check), whereas `analysis.py` and `flags.csv` computed **`+6.8 hPa` / `-6.8 hPa`** against all 7 elevation-adjusted peers. We aligned `report.html` and `DECISIONS.md` to `-6.8 hPa` so every file matches `flags.csv`.

---

## 4. Next Year: Running Unattended on 500 Stations

- **What I would change:** Instead of comparing every station against all other stations, group stations by nearby distance and similar elevation (for example, the 5 closest stations in the same elevation band). Also run file loading in parallel so 500 stations finish quickly, and add a confidence level (high/medium/low) to each flag.
- **What I would drop:** Drop fixed thresholds like `-35 °C` minimum temperature or fixed UTC night hours. With 500 stations across different regions, each station should use its own latitude/longitude to calculate actual sunrise/sunset times and its own seasonal temperature range.
- **What I would never fully automate:** Automatically changing sensor numbers (`correct`) or permanently turning off a station/channel (`exclude` for weeks). A script should raise a ticket for a human to review first, because auto-correcting the wrong offset can silently ruin good data.

---

## 5. By Hand: When Is the Sun Highest at S04 on 20 March 2025?

- From `stations.csv`, **S04** is at longitude **105.146° West** (`-105.146°`).
- The Earth spins 360° in 24 hours, which is **15° per hour** (or 4 minutes per degree).
- Dividing `105.146° / 15°` gives **7.01 hours**, or **7 hours and 1 minute** behind UTC.
- Around March 20 (the spring equinox), solar noon at Greenwich (`0°`) happens at roughly `12:07–12:08 UTC` because of the Equation of Time (+7.5 minutes).
- Adding those together: `12:00 + 7h 01m + 7.5m` ≈ **19:08 UTC**.

**Why this helps (and its limits):** In `S04.csv` on March 20, sunlight (`ghi_wm2`) peaks around `19:40 UTC` (close to 19:08 UTC, with small shifts from clouds and 10-minute averaging). That supports S04's clock being set to UTC, while a multi-hour shift (like S06's `-6 hours`) moves the peak to around `13:00 UTC`. Because clouds and 10-minute averaging can shift the observed peak by ~20–30 minutes, solar noon is useful supporting evidence for large clock jumps rather than definitive proof of minute-level accuracy.
