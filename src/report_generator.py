"""Generate a coordinator-friendly, A4-printable 2-page HTML report."""

from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any, Dict, List
import pandas as pd

from src.loader import DataPack


def _compute_station_health(
    pack: DataPack,
    flags_df: pd.DataFrame,
    gps_summaries: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Compute per-station data completeness, affected hours, and plain-English status."""
    rows: List[Dict[str, Any]] = []
    for st in sorted(pack.station_data.keys()):
        df = pack.station_data[st]
        meta = pack.stations.loc[st] if st in pack.stations.index else None
        name = str(meta["name"]) if meta is not None and "name" in meta else st
        elev = f"{int(meta['elevation_m'])} m" if meta is not None and pd.notna(meta.get("elevation_m")) else "N/A"

        st_flags = flags_df[flags_df["station_id"] == st] if not flags_df.empty else pd.DataFrame()
        n_flags = len(st_flags)
        issues = st_flags["issue"].tolist() if n_flags else []
        actions = st_flags["action"].tolist() if n_flags else []

        # Estimate usable record share (without treating flag count alone as health)
        total_expected = 6048
        valid_ts = df["ts"].dropna().nunique()
        pct_present = min(100.0, (valid_ts / total_expected) * 100.0)

        # Plain-English status & spring climate summary suitability
        if n_flags == 0:
            status = "Healthy"
            badge = "ok"
            climate_use = "Yes (Full)"
            summary_note = "All sensors & GPS clock normal."
        elif "anemometer_scaling_mismatch" in issues:
            status = "Needs Visit"
            badge = "urgent"
            climate_use = "Partial (Exclude wind after Mar 26)"
            summary_note = "New anemometer under-reads wind (~73% low) since Mar 26."
        elif "pressure_calibration_offset" in issues:
            status = "Needs Calib."
            badge = "warn"
            climate_use = "Yes (Correct pressure -6.5 hPa)"
            summary_note = "Spare pressure board +6.5 hPa high since Mar 21."
        elif "logger_clock_offset" in issues:
            status = "Clock Fixable"
            badge = "warn"
            climate_use = "Yes (Shift +6h to UTC)"
            summary_note = "Clock jumped -6h after Mar 24 battery swap."
        elif "rain_gauge_blockage_suspected" in issues or "rain_extreme_spike_or_artifact" in issues:
            status = "Resolved"
            badge = "info"
            climate_use = "Partial (Exclude rain Mar 23–Apr 2)"
            summary_note = "Funnel clogged Mar 23–Apr 2; cleaned Apr 2."
        elif "sensor_flatline" in issues or "temp_sentinel_or_out_of_range" in issues:
            status = "Monitor"
            badge = "info"
            climate_use = "Yes (Exclude 4 spikes + Mar 18–21 temp)"
            summary_note = "4 temp spikes & 80h flatline; recovered Mar 21."
        elif "rh_out_of_bounds" in issues:
            status = "Monitor"
            badge = "info"
            climate_use = "Partial (Exclude RH Mar 7–11; check map)"
            summary_note = "RH >100% Mar 7–11; GPS 20.5 km from install sheet."
        else:
            status = "Resolved"
            badge = "info"
            climate_use = "Yes (Deduplicate Apr 5; Mar 16–18 gap)"
            summary_note = "36h SIM outage (Mar 16–18) & Apr 5 duplicate day."

        gps_info = gps_summaries.get(st, {})
        rows.append(
            {
                "station_id": st,
                "name": name,
                "elev": elev,
                "rows": len(df),
                "pct_present": pct_present,
                "n_flags": n_flags,
                "status": status,
                "badge": badge,
                "climate_use": climate_use,
                "summary_note": summary_note,
                "gps_dist_m": gps_info.get("median_distance_m"),
            }
        )
    return rows


def _build_usability_svg(pack: DataPack, flags_df: pd.DataFrame) -> str:
    """Build a compact horizontal SVG bar chart comparing clean vs. affected hours per station."""
    stations = sorted(pack.station_data.keys())
    total_hours = 6048 / 6.0  # 1008 hours in 6 weeks
    bar_h = 18
    gap = 7
    left_pad = 42
    chart_w = 270
    svg_h = len(stations) * (bar_h + gap) + 28

    bars = []
    for idx, st in enumerate(stations):
        y = 8 + idx * (bar_h + gap)
        st_flags = flags_df[flags_df["station_id"] == st] if not flags_df.empty else pd.DataFrame()

        # Calculate distinct affected hours from flags (excluding metadata-only keep flags)
        excl_hours = 0.0
        corr_hours = 0.0
        for _, f in st_flags.iterrows():
            if f["action"] == "keep":
                continue
            s_ts = pd.to_datetime(f["start_utc"], errors="coerce")
            e_ts = pd.to_datetime(f["end_utc"], errors="coerce")
            if pd.notna(s_ts) and pd.notna(e_ts):
                hrs = max(1 / 6.0, (e_ts - s_ts).total_seconds() / 3600.0 + (1 / 6.0))
                if f["action"] == "correct":
                    corr_hours += hrs
                else:
                    excl_hours += hrs

        excl_hours = min(total_hours, excl_hours)
        corr_hours = min(total_hours - excl_hours, corr_hours)
        clean_hours = max(0.0, total_hours - excl_hours - corr_hours)

        w_clean = (clean_hours / total_hours) * chart_w
        w_corr = (corr_hours / total_hours) * chart_w
        w_excl = (excl_hours / total_hours) * chart_w

        clean_pct = (clean_hours / total_hours) * 100.0
        bars.append(
            f'<text x="0" y="{y + 13}" font-size="10.5" font-weight="600" fill="#1e293b">{escape(st)}</text>'
            f'<rect x="{left_pad}" y="{y}" width="{w_clean:.1f}" height="{bar_h}" fill="#0d9488" rx="2"/>'
            f'<rect x="{left_pad + w_clean:.1f}" y="{y}" width="{w_corr:.1f}" height="{bar_h}" fill="#f59e0b"/>'
            f'<rect x="{left_pad + w_clean + w_corr:.1f}" y="{y}" width="{w_excl:.1f}" height="{bar_h}" fill="#e11d48"/>'
            f'<text x="{left_pad + chart_w + 6}" y="{y + 13}" font-size="10" fill="#475569">{clean_pct:.0f}% clean</text>'
        )

    legend_y = svg_h - 8
    return (
        f'<svg viewBox="0 0 385 {svg_h}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="Clean vs affected data hours per station">'
        + "".join(bars)
        + f'<rect x="{left_pad}" y="{legend_y - 8}" width="9" height="9" fill="#0d9488" rx="1"/>'
        f'<text x="{left_pad + 13}" y="{legend_y}" font-size="9.5" fill="#475569">Clean</text>'
        f'<rect x="{left_pad + 55}" y="{legend_y - 8}" width="9" height="9" fill="#f59e0b" rx="1"/>'
        f'<text x="{left_pad + 68}" y="{legend_y}" font-size="9.5" fill="#475569">Correctable (1 ch.)</text>'
        f'<rect x="{left_pad + 165}" y="{legend_y - 8}" width="9" height="9" fill="#e11d48" rx="1"/>'
        f'<text x="{left_pad + 178}" y="{legend_y}" font-size="9.5" fill="#475569">Exclude / Gap</text>'
        f"</svg>"
    )


def _build_wind_evidence_svg(pack: DataPack) -> str:
    """Build a small SVG comparing S07 vs S08 daily mean wind speed before and after Mar 26."""
    if "S07" not in pack.station_data or "S08" not in pack.station_data:
        return ""

    s07 = pack.station_data["S07"].dropna(subset=["ts"]).copy()
    s08 = pack.station_data["S08"].dropna(subset=["ts"]).drop_duplicates("ts").copy()
    s07["day"] = s07["ts"].dt.strftime("%Y-%m-%d")
    s08["day"] = s08["ts"].dt.strftime("%Y-%m-%d")

    d7 = s07.groupby("day")["wind_kmh"].mean()
    d8 = s08.groupby("day")["wind_kmh"].mean()
    days = sorted(set(d7.index).intersection(d8.index))
    if not days:
        return ""

    w, h = 385, 125
    pad_l, pad_r, pad_t, pad_b = 30, 10, 12, 22
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    max_v = max(float(d7.max()), float(d8.max()), 15.0)

    def pts(series: pd.Series) -> str:
        coords = []
        for i, d in enumerate(days):
            x = pad_l + (i / max(1, len(days) - 1)) * pw
            y = pad_t + ph - (float(series[d]) / max_v) * ph
            coords.append(f"{x:.1f},{y:.1f}")
        return " ".join(coords)

    swap_idx = days.index("2025-03-26") if "2025-03-26" in days else len(days) // 2
    swap_x = pad_l + (swap_idx / max(1, len(days) - 1)) * pw

    return (
        f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="S07 vs S08 daily mean wind speed">'
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + ph}" stroke="#cbd5e1" stroke-width="1"/>'
        f'<line x1="{pad_l}" y1="{pad_t + ph}" x2="{pad_l + pw}" y2="{pad_t + ph}" stroke="#cbd5e1" stroke-width="1"/>'
        f'<line x1="{swap_x:.1f}" y1="{pad_t}" x2="{swap_x:.1f}" y2="{pad_t + ph}" stroke="#e11d48" stroke-dasharray="3,3" stroke-width="1.2"/>'
        f'<text x="{swap_x + 3:.1f}" y="{pad_t + 9}" font-size="8.5" fill="#e11d48">Mar 26 swap</text>'
        f'<polyline fill="none" stroke="#94a3b8" stroke-width="1.6" points="{pts(d8)}"/>'
        f'<polyline fill="none" stroke="#0f172a" stroke-width="2" points="{pts(d7)}"/>'
        f'<text x="4" y="{pad_t + 8}" font-size="8.5" fill="#64748b">{max_v:.0f}</text>'
        f'<text x="8" y="{pad_t + ph}" font-size="8.5" fill="#64748b">0</text>'
        f'<text x="{pad_l}" y="{h - 5}" font-size="8.5" fill="#64748b">Mar 01</text>'
        f'<text x="{pad_l + pw - 32}" y="{h - 5}" font-size="8.5" fill="#64748b">Apr 11</text>'
        f'<line x1="{pad_l + 60}" y1="{h - 9}" x2="{pad_l + 75}" y2="{h - 9}" stroke="#0f172a" stroke-width="2"/>'
        f'<text x="{pad_l + 79}" y="{h - 5}" font-size="8.5" fill="#334155">S07 (Riverbend)</text>'
        f'<line x1="{pad_l + 165}" y1="{h - 9}" x2="{pad_l + 180}" y2="{h - 9}" stroke="#94a3b8" stroke-width="1.6"/>'
        f'<text x="{pad_l + 184}" y="{h - 5}" font-size="8.5" fill="#334155">S08 (Plains Ref.)</text>'
        f"</svg>"
    )


def generate_html_report(
    pack: DataPack,
    flags_df: pd.DataFrame,
    gps_summaries: Dict[str, Dict[str, Any]],
    output_path: str | Path = "report.html",
) -> Path:
    """Render a clean, A4 2-page printable HTML report for the network coordinator."""
    out = Path(output_path)
    health_rows = _compute_station_health(pack, flags_df, gps_summaries)
    usability_svg = _build_usability_svg(pack, flags_df)
    wind_svg = _build_wind_evidence_svg(pack)

    total_records = sum(len(df) for df in pack.station_data.values())
    n_stations = len(pack.station_data)
    n_flags = len(flags_df)
    n_exclude = int((flags_df["action"] == "exclude").sum()) if not flags_df.empty else 0
    n_correct = int((flags_df["action"] == "correct").sum()) if not flags_df.empty else 0
    n_keep = int((flags_df["action"] == "keep").sum()) if not flags_df.empty else 0

    table_rows_html = "\n".join(
        f"""<tr>
          <td><strong>{escape(r['station_id'])}</strong><br><span class="sub">{escape(r['name'])}</span></td>
          <td>{escape(r['elev'])}</td>
          <td><span class="badge badge-{r['badge']}">{escape(r['status'])}</span></td>
          <td>{escape(r['summary_note'])}</td>
          <td>{escape(r['climate_use'])}</td>
        </tr>"""
        for r in health_rows
    )

    generated_date = datetime.now().strftime("%Y-%m-%d")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ridgeline Weather Network — 6-Week Data Quality Report</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 11mm 13mm;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, Arial, sans-serif;
    color: #1e293b;
    background: #f8fafc;
    margin: 0;
    padding: 16px;
    font-size: 11.5px;
    line-height: 1.42;
  }}
  .page {{
    max-width: 210mm;
    margin: 0 auto 18px auto;
    background: #ffffff;
    padding: 18px 22px;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
  }}
  @media print {{
    body {{ background: #fff; padding: 0; font-size: 10.2px; line-height: 1.35; }}
    .page {{
      max-width: none;
      margin: 0;
      padding: 0;
      border: none;
      border-radius: 0;
    }}
    .page-break {{ page-break-before: always; break-before: page; }}
  }}
  header {{
    border-bottom: 2px solid #0f172a;
    padding-bottom: 8px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 12px;
  }}
  h1 {{ font-size: 17px; margin: 0; color: #0f172a; letter-spacing: -0.2px; }}
  .subtitle {{ font-size: 11px; color: #475569; margin-top: 2px; }}
  .meta-right {{ text-align: right; font-size: 10px; color: #64748b; white-space: nowrap; }}
  h2 {{
    font-size: 12.5px;
    color: #0f172a;
    border-left: 3px solid #0d9488;
    padding-left: 7px;
    margin: 12px 0 6px 0;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 8px;
    margin-bottom: 10px;
  }}
  .kpi {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 7px 9px;
  }}
  .kpi-val {{ font-size: 15px; font-weight: 700; color: #0f172a; }}
  .kpi-lbl {{ font-size: 9.5px; color: #64748b; }}
  .two-col {{
    display: grid;
    grid-template-columns: 1.05fr 0.95fr;
    gap: 14px;
    align-items: start;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 10.2px;
    margin-top: 4px;
  }}
  th, td {{
    border-bottom: 1px solid #e2e8f0;
    padding: 5px 6px;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: #f1f5f9;
    color: #334155;
    font-weight: 600;
  }}
  .sub {{ color: #64748b; font-size: 9.2px; }}
  .badge {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 10px;
    font-size: 9.2px;
    font-weight: 600;
    white-space: nowrap;
  }}
  .badge-ok {{ background: #dcfce7; color: #166534; }}
  .badge-urgent {{ background: #ffe4e6; color: #9f1239; }}
  .badge-warn {{ background: #fef3c7; color: #92400e; }}
  .badge-info {{ background: #e0f2fe; color: #075985; }}
  .callout {{
    background: #fff1f2;
    border: 1px solid #fecdd3;
    border-left: 4px solid #e11d48;
    border-radius: 5px;
    padding: 9px 11px;
    margin: 8px 0;
  }}
  .callout h3 {{ margin: 0 0 4px 0; font-size: 12px; color: #9f1239; }}
  .box {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 8px 10px;
    margin-top: 6px;
  }}
  ul {{ margin: 4px 0 4px 16px; padding: 0; }}
  li {{ margin-bottom: 3px; }}
  .chart-card {{
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 8px 10px;
    background: #fff;
  }}
  .chart-title {{ font-size: 10.5px; font-weight: 600; color: #334155; margin-bottom: 4px; }}
  @media (max-width: 720px) {{
    .kpi-grid, .two-col {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>

<section class="page">
  <header>
    <div>
      <h1>Ridgeline Weather Network — Data Quality Summary</h1>
      <div class="subtitle">6-Week Audit (1 Mar – 11 Apr 2025) • 8 Volunteer Stations (1,437 m – 2,913 m)</div>
    </div>
    <div class="meta-right">Prepared for Network Coordinator<br>Report Date: {generated_date}</div>
  </header>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-val">{n_stations} Stations</div><div class="kpi-lbl">{total_records:,} total 10-min records</div></div>
    <div class="kpi"><div class="kpi-val">{n_flags} Issue Periods</div><div class="kpi-lbl">{n_exclude} exclude • {n_correct} correct • {n_keep} keep</div></div>
    <div class="kpi"><div class="kpi-val">1 Priority Visit</div><div class="kpi-lbl">S07 Riverbend Farm (wind sensor)</div></div>
    <div class="kpi"><div class="kpi-val">5 Ready + 3 Partial</div><div class="kpi-lbl">Usable for Spring Climate Summary</div></div>
  </div>

  <div class="two-col">
    <div>
      <h2>1. Overall Data Quality Summary</h2>
      <p style="margin:4px 0;">
        Overall, the network is in <strong>good shape</strong>: most temperature, humidity, sunlight, and pressure
        readings are genuine and physically consistent. Every major anomaly was traced to a real-world cause
        (battery swaps, spare parts installed without calibration, a clogged rain funnel, or brief sensor faults)
        rather than random bad weather.
      </p>
      <p style="margin:4px 0;">
        <strong>Important:</strong> Flag counts alone do not measure station health. For example, <strong>S03</strong>
        had 5 flags, but 4 were single 10-minute glitches and the sensor recovered. Meanwhile, <strong>S07</strong>
        had only 1 flag, yet its wind readings have been unusable for 2.5 weeks.
      </p>
    </div>
    <div class="chart-card">
      <div class="chart-title">Data Usability by Station (6-Week Window)</div>
      {usability_svg}
    </div>
  </div>

  <h2>2. Station-by-Station Health &amp; Spring Summary Suitability</h2>
  <table>
    <thead>
      <tr>
        <th style="width:18%;">Station</th>
        <th style="width:9%;">Elev.</th>
        <th style="width:12%;">Status</th>
        <th style="width:35%;">Key Finding (with Evidence)</th>
        <th style="width:26%;">Spring Climate Summary</th>
      </tr>
    </thead>
    <tbody>
      {table_rows_html}
    </tbody>
  </table>
</section>

<section class="page page-break">
  <header>
    <div>
      <h1>Technician Action Plan &amp; Climate Summary Guidance</h1>
      <div class="subtitle">Evidence-Based Recommendations &amp; Uncertainties • Ridgeline Weather Network</div>
    </div>
    <div class="meta-right">Page 2 of 2</div>
  </header>

  <div class="callout">
    <h3>3. Recommended Station for Next Week's Technician Visit: S07 — Riverbend Farm</h3>
    <p style="margin:0 0 5px 0;">
      <strong>Why S07 was selected first:</strong> On <strong>26 March</strong>, a volunteer replaced cracked anemometer
      cups with a spare unit of a <em>different brand</em>. Since that day, S07's wind speed dropped to roughly
      <strong>27% of nearby stations</strong> (2.3 km/h vs. 8.4 km/h at S08 Plains Grange Hall). Unlike S02's pressure
      offset or S06's 6-hour clock shift, we <strong>cannot safely fix S07 in software</strong> because the new
      anemometer's calibration factor is unknown. It is an ongoing, unrecoverable loss of wind data until inspected.
    </p>
    <p style="margin:0;">
      <strong>What the technician should inspect first at S07:</strong>
      (1) Identify the brand/model of the replacement anemometer; (2) verify its wiring and pulse-per-revolution
      specification; (3) update the logger's wind calibration multiplier and spin-test against a handheld anemometer.
    </p>
  </div>

  <div class="two-col">
    <div>
      <h2>4. Secondary Follow-Ups (Do Not Need Immediate Truck Roll)</h2>
      <ul>
        <li><strong>S02 (North Mesa School) — Pressure:</strong> Spare pressure board installed Mar 21 at 11:00 AM local time reads <strong>+6.5 hPa high</strong> vs. neighboring stations. <em>Fix:</em> Subtract 6.5 hPa in analysis now; calibrate with a reference barometer on the next routine visit.</li>
        <li><strong>S06 (South Hills Fire Station) — Clock:</strong> After Mar 24 battery swap, logger clock shifted <strong>-6 hours</strong> (local time instead of UTC). <em>Fix:</em> Shift timestamps +6h in analysis; ask a local volunteer to reset the logger clock to UTC.</li>
        <li><strong>S05 (Eastside Rec Centre) — Map Location:</strong> GPS consistently places S05 <strong>20.5 km north</strong> (39.754°N vs. 39.570°N on the install sheet — likely a swapped-digit typo). Weather data is valid; verify the install sheet.</li>
        <li><strong>S04 (Foothills Garden) &amp; S08 (Plains):</strong> S04's clogged rain funnel was cleared Apr 2; S08's SIM outage (Mar 16–18) and Apr 5 duplicate day are already resolved.</li>
      </ul>
    </div>
    <div class="chart-card">
      <div class="chart-title">Evidence: S07 Wind Drop After Mar 26 Anemometer Swap</div>
      {wind_svg}
      <div class="sub" style="margin-top:3px;">Daily mean wind speed (km/h). S07 tracked S08 closely (ratio 1.00) before Mar 26, then dropped to 0.27× after the spare unit was fitted.</div>
    </div>
  </div>

  <h2>5. Guidance for the Spring Climate Summary</h2>
  <div class="two-col">
    <div class="box">
      <strong>Suitable Stations (Use with Confidence):</strong>
      <ul>
        <li><strong>S01 (Saddle Ridge Hut):</strong> 100% usable. Cold temperatures (-18.7 °C) and 60 km/h winds are real high-mountain weather (2,913 m).</li>
        <li><strong>S02, S03, S06, S08:</strong> Suitable after applying the simple exclusions/corrections listed in the table (e.g., S06 +6h clock fix, S02 -6.5 hPa pressure fix, S08 Apr 5 deduplication).</li>
      </ul>
    </div>
    <div class="box">
      <strong>Exclude or Treat Cautiously:</strong>
      <ul>
        <li><strong>S07 Wind (from Mar 26 onward):</strong> Exclude from wind averages until calibrated.</li>
        <li><strong>S04 Rain (Mar 23 – Apr 2):</strong> Exclude; funnel was blocked by leaves/nest and dumped 33.4 mm during cleaning on Apr 2.</li>
        <li><strong>S05 Humidity (Mar 7 – 11):</strong> Exclude; sensor read 101–105% during sunny weather.</li>
      </ul>
    </div>
  </div>

  <h2>6. Important Uncertainties</h2>
  <ul>
    <li><strong>S02 Pressure Correction (-6.5 hPa):</strong> Estimated from elevation-adjusted peer stations (S03/S04); true accuracy remains within ±0.5–1.0 hPa until checked with a calibrated reference barometer.</li>
    <li><strong>S03 Temperature Sensor:</strong> Recovered after its Mar 18–21 flatline, but 4 brief -40/+85 °C spikes across 6 weeks suggest an intermittent wiring/sensor fault that could recur.</li>
    <li><strong>S04 Pre-Blockage Rain:</strong> Exact hour when leaves began blocking the funnel between Mar 23 and Apr 2 is uncertain; the full dry spell vs. wet peers is conservatively excluded.</li>
  </ul>
</section>

</body>
</html>
"""
    out.write_text(html, encoding="utf-8")
    return out
