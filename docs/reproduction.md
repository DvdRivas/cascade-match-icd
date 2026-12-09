# Reproduction guide

There are two levels of reproduction:

1. **Recompute the metrics from the archived predictions.** Exact: the McNemar p-values are exact binomials and the bootstrap uses fixed seeds.
2. **Re-run inference.** Possible for the cascade with the same resources, not guaranteed to give identical predictions; not possible as such for the baseline (see the end of this guide).

## 0. Environment

```bash
python -m venv .venv && source .venv/bin/activate     # Python 3.13
pip install -r requirements.txt
```

## 1. Check the data

The 40 run files must hold exactly the 238 cases of `ground_truth.xlsx`, once each:

```python
import glob, pandas as pd
gt = set(pd.read_excel("ground_truth.xlsx", dtype=str).file_name)
assert len(gt) == 238
for f in sorted(glob.glob("*/icd1[01]/run*.csv")):
    d = pd.read_csv(f, dtype=str, keep_default_na=False)
    assert len(d) == 238 and d.filename.is_unique and set(d.filename) == gt, f
print("40 runs aligned with the ground truth")
```

## 2. Recompute statistics and the Excel report

```bash
python mcnemar_paired.py         # reads the 40 runs, writes mcnemar_out/
python build_mcnemar_excel.py    # reads mcnemar_out/, writes mcnemar_four_comparisons.xlsx
```

Both scripts overwrite their outputs. To compare against the archived version, run them on a copy of the repository and diff `mcnemar_out/`.

## 3. Re-run inference (cascade-match)

**Work on a copy.** `icd-experiment.py` and the lookup scripts write into the `run*.csv` next to them, so running them in place replaces the archived predictions.

### Resources

Place these files where the scripts can find them (the script folder, or up to three levels above it, or a direct subfolder of those levels). Versions and sources are in `resources/resource_manifest.csv`.

| File | Used by |
|---|---|
| `en_product1.json` (Orphanet alignments, 23 June 2026) | `cascade-match/*/icd-experiment.py` |
| `icd102019en.xml` (WHO ICD-10 2019 ClaML) | ICD-10 experiment and `icd10-lookup.py` |

### Environment variables

```bash
export LMS_HOST="localhost:1234"            # LM Studio server serving medgemma-27b-it
export WHO_CLIENT_ID="..."                  # WHO ICD API credentials (ICD-11 only)
export WHO_CLIENT_SECRET="..."
```

Without WHO credentials the ICD-11 scripts disable the WHO API and cannot resolve those steps.

### Steps

```bash
# 1. Input-only seeds: run1..run10.csv with every result column blank
python lib/make_seeds.py <input.csv> cascade-match/icd10
python lib/make_seeds.py <input.csv> cascade-match/icd11

# 2. Coding
python cascade-match/icd10/icd-experiment.py
python cascade-match/icd11/icd-experiment.py

# 3. Official titles + consistency against ground_truth.xlsx
python cascade-match/icd10/icd10-lookup.py
python cascade-match/icd11/icd11-lookup.py
```

`<input.csv>` holds `filename`, `diagnosis_es`, `diagnosis_en`, `clinical_summary` and the remaining result columns as headers. The caches of the experiment scripts are emptied at the start of each run, so the 10 runs are independent.

## 4. Baseline (baseline-claude)

The baseline ran in Claude Web (Claude Opus 5, reasoning *high*), one new incognito chat per run, with the run's CSV attached and the prompt in `prompts/`. The conversations were not kept, and the same model version may no longer be available, so a re-run is a new experiment rather than a reproduction.

Given new Claude outputs, the lookup scripts score them the same way:

```bash
python baseline-claude/icd10/icd10-lookup.py
python baseline-claude/icd11/icd11-lookup.py
```

Both lookup scripts redo every row by default; `--keep` leaves rows that already have a title and a verdict.
