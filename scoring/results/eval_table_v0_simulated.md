| Run | Repeats | Accuracy | Missed bad | False rollbacks | Inconclusive | Detection window | Fallback rate | Cost per decision | Seconds per decision |
|---|---|---|---|---|---|---|---|---|---|
| static_baseline | 1 | 76.8% | 12.0 | 1.0 | 0.0 | 2.72 | – | – | – |
| eval_haiku_classifier | 3 | 89.9% ± 1.0% | 2.0 ± 0.0 | 3.7 ± 0.6 | 0.0 ± 0.0 | 2.85 ± 0.14 | 0.0% ± 0.0% | $0.0010 ± $0.0000 | 5.6 ± 0.1 |
| eval_haiku_no_classifier | 3 | 87.5% ± 1.8% | 2.0 ± 0.0 | 5.0 ± 1.0 | 0.0 ± 0.0 | 2.80 ± 0.09 | 0.0% ± 0.0% | $0.0009 ± $0.0000 | 5.6 ± 0.0 |
| eval_sonnet_classifier | 3 | 89.3% ± 0.0% | 2.0 ± 0.0 | 4.0 ± 0.0 | 0.0 ± 0.0 | 2.93 ± 0.00 | 0.0% ± 0.0% | $0.0170 ± $0.0000 | 4.7 ± 0.4 |
