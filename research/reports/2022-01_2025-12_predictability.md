# Predictability from 2022-01 to 2025-12

Tested months: 2022-04 to 2025-12, each with models that learned only on the months before. Amounts in USD per ounce.

| Minutes | Model | Correlation | Trades | Before costs | t | Costs | After costs | t | Months won | Passed |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 5 | linear | 0.007 | 19361 | 0.02 | 1.0 | 0.72 | -0.70 | -32.7 | 0 of 45 | no |
| 5 | boosted trees | 0.010 | 18097 | 0.04 | 2.5 | 0.71 | -0.67 | -33.6 | 0 of 45 | no |
| 15 | linear | 0.007 | 10603 | 0.06 | 2.2 | 0.69 | -0.64 | -21.2 | 0 of 45 | no |
| 15 | boosted trees | 0.013 | 11290 | 0.12 | 3.9 | 0.70 | -0.59 | -18.3 | 0 of 45 | no |
| 30 | linear | 0.008 | 6627 | 0.04 | 0.8 | 0.69 | -0.65 | -13.2 | 3 of 45 | no |
| 30 | boosted trees | 0.016 | 7327 | 0.18 | 3.1 | 0.70 | -0.52 | -8.9 | 4 of 45 | no |
| 60 | linear | 0.009 | 3841 | 0.06 | 0.7 | 0.69 | -0.63 | -7.1 | 8 of 45 | no |
| 60 | boosted trees | 0.014 | 4294 | 0.28 | 3.0 | 0.70 | -0.42 | -4.5 | 11 of 45 | no |
| 120 | linear | 0.003 | 2583 | 0.04 | 0.3 | 0.69 | -0.65 | -4.5 | 13 of 45 | no |
| 120 | boosted trees | 0.009 | 2731 | 0.27 | 1.6 | 0.71 | -0.43 | -2.6 | 14 of 45 | no |
| 240 | linear | -0.008 | 1404 | -0.08 | -0.3 | 0.71 | -0.79 | -2.9 | 10 of 45 | no |
| 240 | boosted trees | -0.014 | 1592 | -0.13 | -0.4 | 0.71 | -0.84 | -2.5 | 10 of 45 | no |

## Moves and costs in the tested months

| Minutes | Average move | Average cost | Direction needed |
|---:|---:|---:|---:|
| 5 | 0.96 | 0.70 | 87% |
| 15 | 1.66 | 0.70 | 71% |
| 30 | 2.36 | 0.70 | 65% |
| 60 | 3.41 | 0.70 | 60% |
| 120 | 4.94 | 0.70 | 57% |
| 240 | 7.30 | 0.70 | 55% |
