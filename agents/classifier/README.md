# Canary classifier (v0)

A model that looks at one analysis window of a canary release and predicts whether the canary is **healthy (0)** or **faulty (1)**. The single tool-using agent calls it as a tool during canary analysis.

> **v0 is trained on simulated data.** The simulator follows `docs/data-generation-plan.md`. Real data from fault-injected canary runs will replace it once the pipeline is running.

## Run it

From the repo root, in the dev container (Python 3.10):

```bash
pip install -r agents/classifier/requirements.txt
python agents/classifier/simulate.py    # generate simulated canary runs
python agents/classifier/features.py    # turn raw windows into features + labels
python agents/classifier/train.py       # search, train, evaluate, save results
```

The whole pipeline takes about a minute.

## What each script does

| Script | Input | Output |
|---|---|---|
| `simulate.py` | settings at the top of the file | `data/raw_windows.csv`, `data/runs.csv` |
| `features.py` | `data/raw_windows.csv` | `data/features.csv` (11 features per window) |
| `train.py` | `data/features.csv`, `data/runs.csv` | `results/` |

`train.py` splits by run (65/15/20) and holds out the bad-config fault entirely. It compares logistic regression and gradient-boosted trees with a small hyperparameter search, and scores the best model per release against a fixed threshold rule.

## Results

| File | Contents |
|---|---|
| `results/hp_search.csv` | Every hyperparameter combination tried, with validation score and fit time |
| `results/release_report.csv` | Precision, recall, false rollbacks, missed bad releases and time to detection, for the classifier and the threshold rule, on the test set and the held-out fault |
| `results/learning_curve.png` | Validation score as training data grows |
| `results/compute.json` | Number of fits, total training time, hardware |
| `results/canary_classifier.joblib` | The trained model, its feature list and version label, loaded by the agent tool |

## Notes

- `data/` is not committed. Every run has a fixed seed, so the scripts regenerate identical data.
- Fault type, severity and other run metadata are used only for splitting and reporting, never as features.
- The test set is small (about 10 bad releases), so treat the scores as indicative.

## The agent tool (`tool.py`)

The single tool-using agent calls `canary_classifier(current, previous=None)` during canary analysis. It returns the `classifier` object from the `analysis_output` schema: `called`, `prediction` (`healthy` or `faulty`, cutoff 0.5), `probability` (that the canary is faulty) and `model_version`.

**The model file:** `train.py` saves the final model, its feature list (in order) and a version label to `results/canary_classifier.joblib`. To rebuild it, run the three scripts in **Run it** above. The tool only loads this file; it never retrains or writes anything.

**Shared features:** the tool computes features with the same `compute_features` function as `features.py`, so live and training features are calculated identically.

**Input:** each window is a dictionary with `window`, `weight`, and `canary` and `stable` metrics (`requests`, `errors`, `p50_ms`, `p95_ms`, and `req::<route>` / `err::<route>` per route), the same names as `data/raw_windows.csv`.

**Edge cases:**

| Case | Behavior |
|---|---|
| First window (no previous) | Scored with the change features (`d_*`) set to 0, as in training |
| Current window has no requests from the canary or the stable | Returns `{"called": false}` (not scored; training excluded these windows) |
| Previous window has no requests | Ignored; the current window is scored as a first window |
| Too few requests on a route (< 10) | That route is treated as missing; gradient boosting handles missing values |

**Tests:** `python -m pytest -q agents/classifier/tests`. The fixtures in `tests/fixtures/tool_windows.json` come from `scripts/make_tool_fixtures.py` (rerun it after retraining).