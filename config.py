"""Configuration and documented thresholds for the weather network quality checker."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CheckerConfig:
    """Thresholds and settings for data quality checks.

    All thresholds are documented with physical, hardware, or statistical
    reasoning so they can be adjusted for other data packs of the same format.
    """

    # Expected logging cadence from stations.csv / README (10-minute intervals)
    expected_interval_min: int = 10

    # Physical & regional sensor bounds (Colorado mountain-front spring climatology)
    # Digital temperature sensors commonly emit -40 C or +85 C on bus/power faults;
    # -35 C to +45 C preserves genuine high-elevation cold snaps (e.g., -18.7 C at 2913 m).
    temp_min_c: float = -35.0
    temp_max_c: float = 45.0

    # Relative humidity physical bounds (%)
    rh_min_pct: float = 0.0
    rh_max_pct: float = 100.0

    # Station-level barometric pressure bounds (hPa, covers sea level to >4000 m)
    pressure_min_hpa: float = 500.0
    pressure_max_hpa: float = 1100.0

    # Wind bounds (10-min mean speed km/h, direction degrees)
    wind_min_kmh: float = 0.0
    wind_max_kmh: float = 200.0
    wind_dir_min_deg: float = 0.0
    wind_dir_max_deg: float = 360.0

    # Tipping-bucket rain gauge (0.2 mm resolution; >10 mm in 10 min = >60 mm/h cloudburst)
    rain_min_mm: float = 0.0
    rain_max_10min_mm: float = 10.0
    rain_tip_mm: float = 0.2

    # Global horizontal irradiance bounds (W/m^2; solar constant ~1361 W/m^2)
    ghi_min_wm2: float = 0.0
    ghi_max_wm2: float = 1400.0

    # Flatline (stuck sensor): 18 consecutive identical 10-min readings = 3 hours
    flatline_min_steps: int = 18

    # Single-interval (10-min) step-change thresholds
    step_temp_c: float = 6.0
    step_pressure_hpa: float = 5.0
    step_rh_pct: float = 30.0

    # GPS NMEA validation thresholds
    # 60 s tolerates 1-2 s serial jitter while catching timezone/clock jumps
    gps_clock_offset_max_sec: float = 60.0
    # 100 m tolerates normal 5-15 m horizontal GPS wander while catching site mismatches
    gps_distance_max_m: float = 100.0

    # Cross-station / contextual thresholds
    # Pressure board bias detection: >3 hPa sustained shift relative to network median
    pressure_shift_threshold_hpa: float = 3.0
    pressure_shift_min_steps: int = 144  # 24 hours

    # Wind scaling shift: rolling 48h ratio vs network median drops below 0.5x
    wind_ratio_low_threshold: float = 0.5
    wind_ratio_min_steps: int = 288  # 48 hours

    # Rain funnel blockage: >=7 days of 0.0 mm while >=3 peer stations record >=10 mm
    rain_dry_min_steps: int = 1008  # 7 days
    rain_dry_peer_min_mm: float = 10.0
    rain_dry_min_peers: int = 3

    # Maintenance log matching window around an issue's start/end (hours)
    maint_match_window_hours: int = 36


DEFAULT_CONFIG = CheckerConfig()
