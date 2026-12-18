# Calibration of the Kalshi temperature model (2026-12-18)

What `stale-lines/kalshi_temp.py` uses to price Kalshi's international daily high / low temperature ladders, and
how well it is calibrated. Reproduce with `python research/kalshi_temp/calibrate.py 45 best_match,ecmwf_ifs025,icon_seamless`
(read-only, public data, about 4 minutes).

## Data

- Airport readings (METAR, whole degrees C, every 30 min; Sao Paulo hourly): Iowa State's archive, 2026-10-31 to
  2026-12-18, about 2,340 readings a station, for the ten airports with open Kalshi events (Mexico City has none yet).
- Forecasts as they stood: Open-Meteo's previous-runs API, hourly 2 m temperature at each airport, per model, in two
  vintages: "a day old" (the run from 24 h earlier) and "latest" (the freshest run for each hour, which for past
  hours has seen data from after the moment we replay, so it flatters the model).
- Kalshi: each station's local day (from its open events) and the 20 events settled so far (2026-12-17).

The replay calls the model's own `fair()` at ten moments of every station-day (9 h before the local day to 3 h before
its end), 8,980 samples, and compares "what is still to come" with what the airport then reported.

## Findings

1. **Official value = the readings' extreme, 20 of 20.** On every settled event The Weather Company's official high
   or low equalled the highest / lowest whole-degree METAR of the local day. The model therefore treats the readings
   as near-final (96% equal, 2% a degree either side) and keeps learning that split from each settled day.
2. **GFS is the weakest of the four models here** (high: RMSE 1.65 against ICON 1.17, best match 1.24, ECMWF 1.47;
   low: a -0.83 bias). The mean of the other three beats the mean of four in both vintages (RMSE of what is to come
   1.051 against 1.061 day-old, 0.798 against 0.829 latest), so GFS is left out.
3. **The airport's last two hours of readings help.** Moving each forecast by its gap to the latest readings, faded
   over 6 h, cuts the RMSE from 1.112 to 1.051 (day-old). A 3 h fade is worse (1.076) and a 12 h fade the same (1.050).
4. **Stations have steady biases** of up to a degree (Tokyo low +1.1, Hong Kong low +1.0, Amsterdam low -0.5): the
   airport against the model grid. `BIAS_SEED` holds the mean of the two vintages, shrunk by n / (n + 4).
5. **Error by time to the extreme** (day-old forecasts, bias in): 0.7 at under an hour, 0.8 at 1-3 h, about 1.05-1.1
   from 3 h out to a day. With the latest vintage: 0.6 to 0.75.

## The constants, and the rule that set them

The rule was fixed before looking at the result. Fit `SIG0`, `SIG_SLOPE`, `SIG_MAX`, `LOW_MULT` by likelihood on the
even days of each vintage; then ship the zero-lead sigma of the latest vintage, the day-old vintage's level at 18 h,
a straight line between, and the mean of the two low multipliers. The tracker's real forecasts are a few hours old,
between the two vintages.

| | SIG0 | SIG_SLOPE | SIG_MAX | LOW_MULT |
|---|---|---|---|---|
| fit, day-old vintage | 0.55 | 0.04 | 0.8 | 1.15 |
| fit, latest vintage | 0.45 | 0.005 | 0.5 | 1.15 |
| **shipped** | **0.45** | **0.019** | **0.8** | **1.15** |

sigma^2 = base(lead)^2 + the spread of the three models^2, base = min(SIG_MAX, SIG0 + SIG_SLOPE x hours to the extreme),
times LOW_MULT for a low.

## Reliability with the shipped constants (odd days, not used in the fit)

How often a 2-degree band happened against the probability the model gave it, day-old forecasts:

| model said | before the day | first half of the day | second half |
|---|---|---|---|
| 3-10% (mean 6%) | 3.8% | 4.9% | 5.7% |
| 10-20% (14.5%) | 10.2% | 12.9% | 15.9% |
| 20-35% (27.5%) | 23.2% | 26.4% | 26.0% |
| 35-50% (42.5%) | 43.2% | 42.7% | 38.6% |
| 50-65% (57.8%) | 63.6% | 59.8% | 62.8% |
| 65-80% (72%) | 75.7% | 70.7% | 69.1% |
| 80-90% (85%) | 69.7% (n=33) | 84.7% | 84.1% |
| 90-97% (94%) | n/a | 90.7% | 94.2% |

Within about 4c across the 20-80c range the paper test quotes in. With the latest vintage the model is too cautious
(bands it puts at 27% happen 16-18% of the time, bands at 72% happen 80-87%): that vintage has seen the future, so the
truth sits between the two tables, and the shipped sigma is if anything a little wide.

## Limits

- One settled day of official values. If The Weather Company's number starts to differ from the METAR extreme, the
  model only learns it a day at a time.
- 45 days of one season. Biases and sigma will drift; the bias is updated online, sigma is not.
- The replay's forecasts are either older or newer than what the tracker really has. The paper test is the real check.
