# DECISIONS.md

## 1. The Visit – Technician Allocation

I recommend visiting **S07 (Riverbend Farm)** first instead of S02 (North Mesa School).

On 26 March, the old wind sensor at S07 was replaced with a different brand. After this change, its wind readings became much lower. The comparison ratio dropped from 1.24 to 0.28, which is only about 23% of the earlier level.

The maintenance log also confirms that the new sensor was installed without checking its calibration.

**What the technician should do during the one-hour visit:**

1. Check the new wind sensor's model and manufacturer details.
2. Check the wiring and connection to the data logger.
3. Check the sensor's pulse settings and calibration value.
4. Compare its readings with a calibrated handheld wind meter.
5. Record the correct settings before making any changes.

I chose S07 over S02 because S07 needs a physical inspection. We do not know the correct calibration value, so we cannot safely fix its readings using software alone.

S02 has a pressure shift of about +6.8 hPa after its pressure board was replaced. This looks suitable for a software correction of -6.8 hPa, after confirming the reference comparison. Therefore, S07 is the higher priority for the technician visit.

## 2. The Least Certain Call

My least certain decision is the **S04 rain gauge blockage period**.

S04 recorded 0.0 mm of rain for about 10.4 days, from 23 March to 2 April. During this period, seven other stations recorded between 28.0 mm and 44.6 mm of rain.

On 2 April, the maintenance team found leaves and a bird nest inside the rain gauge funnel and cleaned it.

After cleaning, S04 recorded 33.4 mm in three 10-minute readings. This supports the possibility that the funnel was blocked.

However, I cannot confirm the exact date when the blockage started. It is also possible that some rain did not fall at S04 even when nearby stations received rain.

I chose **exclude** for this period because the readings may be unreliable.

The most useful additional information would be a manual rain gauge record or reliable radar rainfall data for the S04 location between 23 March and 25 March.

## 3. Where the AI Was Wrong

During the project review, I found an inconsistency in the pressure correction value.

An earlier AI-assisted report and document used a pressure offset of +6.5 hPa. However, the final `flags.csv` contains a value of +6.8 hPa, based on an elevation-adjusted comparison with peer stations.

I checked the values and updated the report and documentation to use +6.8 hPa for the pressure shift and -6.8 hPa for the proposed correction.

This taught me that AI-generated results should not be accepted without checking them against the actual data and calculations.

*Note: This describes the inconsistency found during review. I should only attribute it as an AI mistake if the original AI response or code history confirms that AI produced the incorrect value.*

## 4. Next Year – Running the Checker on 500 Stations

If this checker is used for 500 stations next year, I would make some improvements.

- Compare each station with nearby stations that have similar locations and elevations.
- Use parallel processing to handle large amounts of data faster.
- Keep thresholds configurable instead of using the same fixed values everywhere.
- Give each detected issue a confidence level, such as high, medium or low.
- Use local sunrise and sunset times when checking sunlight readings.

Some decisions should always need human review. For example, the system should not automatically correct sensor readings or permanently exclude a station without strong evidence.

The checker should help people make decisions, not make every important decision on its own.

## 5. By Hand – Calculating Solar Noon at S04

I calculated the approximate solar noon at S04 on 20 March 2025.

S04 longitude = -105.146° (105.146° West).

The Earth rotates 15 degrees in one hour. Therefore:

105.146 ÷ 15 = 7.01 hours

This means S04 is about 7 hours and 1 minute behind UTC in local solar time.

On 20 March, the Equation of Time adds approximately 7.5 minutes to this estimate.

So:

12:00 + 7 hours 1 minute + 7.5 minutes

**Approximate solar noon = 19:08 UTC.**

The actual sunlight reading (GHI) at S04 reached its maximum around 19:40 UTC.

This is reasonably close to the calculated time. It supports the idea that the station clock is not showing a large hour-level error.

However, solar noon is only a supporting check. Clouds and 10-minute averaging can shift the measured peak, so it cannot prove minute-level clock accuracy.
