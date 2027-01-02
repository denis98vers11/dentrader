# Predictability from 2026-01 to 2026-09

Tested months: 2026-04 to 2026-09, each with models that learned only on the months before. Amounts in USD per ounce.

| Minutes | Model | Correlation | Trades | Before costs | t | Costs | After costs | t | Months won | Passed |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 5 | linear | 0.017 | 3199 | 0.17 | 2.1 | 0.96 | -0.79 | -8.5 | 0 of 6 | no |
| 5 | boosted trees | 0.024 | 2868 | 0.28 | 3.4 | 0.96 | -0.68 | -7.6 | 0 of 6 | no |
| 15 | linear | 0.011 | 1867 | 0.15 | 0.9 | 0.96 | -0.82 | -4.7 | 0 of 6 | no |
| 15 | boosted trees | 0.016 | 1794 | 0.44 | 2.5 | 0.95 | -0.51 | -3.0 | 0 of 6 | no |
| 30 | linear | 0.011 | 1141 | 0.22 | 0.7 | 0.98 | -0.75 | -2.4 | 1 of 6 | no |
| 30 | boosted trees | 0.013 | 1182 | 0.33 | 0.9 | 0.96 | -0.64 | -1.8 | 0 of 6 | no |
| 60 | linear | 0.003 | 679 | 0.41 | 0.7 | 0.98 | -0.58 | -0.9 | 1 of 6 | no |
| 60 | boosted trees | 0.007 | 719 | 0.73 | 1.4 | 0.96 | -0.23 | -0.4 | 3 of 6 | no |
| 120 | linear | -0.010 | 433 | 0.46 | 0.5 | 0.99 | -0.53 | -0.5 | 4 of 6 | no |
| 120 | boosted trees | 0.007 | 454 | 0.48 | 0.6 | 0.96 | -0.49 | -0.6 | 2 of 6 | no |
| 240 | linear | -0.040 | 256 | 1.34 | 0.8 | 0.97 | 0.37 | 0.2 | 4 of 6 | no |
| 240 | boosted trees | -0.040 | 277 | 1.92 | 1.3 | 1.02 | 0.90 | 0.6 | 3 of 6 | no |

## Moves and costs in the tested months

| Minutes | Average move | Average cost | Direction needed |
|---:|---:|---:|---:|
| 5 | 2.65 | 0.94 | 68% |
| 15 | 4.55 | 0.94 | 60% |
| 30 | 6.47 | 0.94 | 57% |
| 60 | 9.25 | 0.94 | 55% |
| 120 | 13.57 | 0.93 | 53% |
| 240 | 19.61 | 0.93 | 52% |
