# Reproduction guide

## Overview

The experiment has four stages. Each stage reads and writes the `run*.csv` files of its folder in place:

```text
1. Environment       Python, LM Studio + MedGemma, WHO API credentials, terminology files
2. Run templates     run1..run10.csv with the input columns only, per method and classification
3. cascade-match     icd-experiment.py (codes)  ->  icd1x-lookup.py (official title + consistency)
4. baseline-claude   Claude Web (codes)         ->  icd1x-lookup.py (official title + consistency)
5. Evaluation        verify_consistency.py -> mcnemar_paired.py -> build_mcnemar_excel.py
                     complementary_analyses.py, check_icd11_release.py
```

There are two levels of reproduction:

1. **Recompute the metrics from the archived predictions.** The statistical scripts use the stored `consistency` verdicts. Counts and exact McNemar p-values can be reproduced from these data; numerical reproduction of bootstrap intervals also depends on software versions, seeds, and implementation. To additionally verify the scoring step, recompute the verdicts against `ground_truth.xlsx` using `lib/ground_truth.py`.
2. **Re-run inference.** This is possible for cascade-match with the corresponding models and resources, but identical predictions are not guaranteed. For the Claude Web baseline, reproduction of the original inference cannot be guaranteed; a new run constitutes a new experiment (see Section 4).

For level 1, set up Python (Section 1.2) and go to Section 5: the archived run files are the input. For level 2, follow Sections 1 to 5 in order.

**How the archived runs were produced.** All 40 runs were coded on 3 November 2026 on 255 cases, and the lookup and `consistency` were computed on 4 November 2026. Afterwards, the 17 cases that are few-shot examples in the cascade's disease-identification prompt were removed from every run file and from the ground truth, without new inference, which leaves the 238 evaluated cases. The procedure below starts directly from the 238 cases.

## 1. Prepare the environment

### 1.1 Working copy

Every script in Sections 2 to 5 overwrites files of the repository: the run files, `mcnemar_out/`, `mcnemar_four_comparisons.xlsx` and `analysis_out/`. Clone the repository twice, or copy it, and work in one copy only, so that the archived results stay intact for comparison:

```bash
git clone https://github.com/DvdRivas/cascade-match-icd.git cascade-match-icd-archived
cp -r cascade-match-icd-archived cascade-match-icd-work
cd cascade-match-icd-work
```

All commands below run from the root of the working copy.

### 1.2 Python

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` pins the versions tested for this guide. The library versions of the original runs were not recorded (see `environment/system_info.md`).

### 1.3 LM Studio and MedGemma (cascade-match only)

1. Install LM Studio. The original runs used LM Studio 0.4.18-1 on Ubuntu 24.04 with an NVIDIA RTX 6000 Pro Blackwell (96 GB).
2. Download MedGemma 27B IT in GGUF format with **Q4_K_XL** quantization.
3. Check that the model is listed under the key `medgemma-27b-it`, which is the name `icd-experiment.py` requests (`MODEL_NAME`):

   ```bash
   lms ls
   ```

4. Start the local server. It listens on `localhost:1234` by default:

   ```bash
   lms server start
   ```

   If LM Studio runs on another machine, enable *Serve on Local Network* in its developer settings and point `LMS_HOST` to that machine (Section 1.4).
5. **Do not load the model yourself.** `icd-experiment.py` loads it with `seed = 42`, but the seed only applies when the script performs the load; if LM Studio already holds the model (for example, loaded from the interface with other settings), the script reuses that instance. Unload everything before each experiment:

   ```bash
   lms unload --all
   ```

The script sets `temperature = 0` on every request and sends 20 cases at a time. At temperature 0 decoding is greedy, so differences between runs come from engine non-determinism, not from sampling.

### 1.4 Environment variables

```bash
export LMS_HOST="localhost:1234"     # LM Studio server
export WHO_CLIENT_ID="..."           # WHO ICD API credentials
export WHO_CLIENT_SECRET="..."
```

Credentials are requested at <https://icd.who.int/icdapi>. They are needed by every script that touches ICD-11: `cascade-match/icd11/icd-experiment.py` (WHO `/search` and the hierarchy), both `icd11-lookup.py` scripts and `check_icd11_release.py`. Without them, those scripts report the missing credentials and cannot resolve the ICD-11 steps: the lookup scripts stop, and the ICD-11 experiment runs with the WHO API disabled. The ICD-10 scripts work offline.

### 1.5 Terminology files

| File | Version | Needed by |
|---|---|---|
| `en_product1.json` | Orphanet alignments of 23 June 2026 | `cascade-match/icd10/icd-experiment.py`, `cascade-match/icd11/icd-experiment.py` |
| `icd102019en.xml` | WHO ICD-10 2019 ClaML | `cascade-match/icd10/icd-experiment.py`, both `icd10-lookup.py` |

They are not redistributed in the repository; sources and checksums are in `resources/resource_manifest.csv`. Place both files at the root of the working copy: the scripts search their own folder and up to three levels above it, plus the direct subfolders of those levels. Check that the Orphanet file is the same version:

```bash
sha256sum en_product1.json    # expected: 480e79e666defee1fae5e50b5836f4b3841642e29aafb2f291870f19bc3364ae
```

## 2. Prepare the run templates (cascade-match)

Each method and classification has its own folder with ten run files, `run1.csv` to `run10.csv`. Before coding, every run file holds the same template: the 238 cases with the four input columns filled (`filename`, `diagnosis_es`, `diagnosis_en`, `clinical_summary`) and every result column empty, including `core_diagnosis`, which MedGemma generates in each run. The ICD-10 and ICD-11 templates differ only in the names of the code and lookup columns.

`lib/make_seeds.py` builds the ten copies from any CSV with the right header. The archived `run1.csv` of the same folder serves as that input: its four input columns hold exactly the texts the models received.

```bash
python lib/make_seeds.py cascade-match/icd10/run1.csv cascade-match/icd10
python lib/make_seeds.py cascade-match/icd11/run1.csv cascade-match/icd11
```

Each command reads `run1.csv`, then overwrites `run1.csv` to `run10.csv` of that folder with the blank template (238 rows each). The script calls these files "seeds"; they are input templates and have nothing to do with the model's random seed.

## 3. Run cascade-match

### 3.1 Coding

```bash
lms unload --all
python cascade-match/icd10/icd-experiment.py
lms unload --all
python cascade-match/icd11/icd-experiment.py
```

Each script loads MedGemma once and processes `run1.csv` to `run10.csv` of its folder one after another. For every case it:

1. Asks MedGemma for the standard name of the disease (`core_diagnosis`).
2. Runs the cascade, first with `diagnosis_en` and then with `core_diagnosis`: exact and fuzzy match in Orphanet, then the ICD-10 ClaML catalogue (ICD-10) or WHO `/search` (ICD-11), with MedGemma validating or choosing among candidates. The first step that yields a code ends the cascade; if none does, the case gets `NA`.
3. Writes the code, the full code, the route (`match_type`, `match_source`, `mapping_relation`) and the hierarchy columns.

Every row of the run file is processed and the file is overwritten in place. Per-diagnosis caches are cleared at the beginning of each run to prevent the reuse of previously cached predictions. This procedure does not guarantee statistical independence across runs or deterministic inference.

Each script appends a session record to `experiment-runs.log` in its folder. The ICD-11 script also keeps `chapter_cache.json`, which only stores the chapter and hierarchy of each category and does not affect the code or the verdict.

### 3.2 Official title and consistency

```bash
python cascade-match/icd10/icd10-lookup.py
python cascade-match/icd11/icd11-lookup.py
```

Each lookup script processes the ten run files of its folder in two phases:

1. **Official title.** It looks up the emitted code, as written, in ClaML 2019 or in WHO ICD-11 MMS 2024-01, and writes the title in `icd10_lookup` / `icd11_lookup`. `NA` rows get `NA`; a code with no title in the classification gets an empty cell. This column is descriptive and does not affect the evaluation.
2. **Consistency.** `lib/ground_truth.py` matches each row to `ground_truth.xlsx` by `filename`, truncates both the emitted code and the reference at the first dot, and writes `consistency = yes` if they are equal and `no` otherwise. `NA` scores `no`.

By default every row is recomputed. `--keep` only fills rows that still lack a title or a verdict. Each script appends a record to `lookup-runs.log`.

A new cascade run is not expected to match the archived one row for row: 3 to 4 cases per arm already change category across the 10 archived runs.

## 4. Run baseline-claude

The baseline has no script for the coding step: Claude assigns the codes in Claude Web, and its answers are pasted into the run files. Then the same lookup scripts as in Section 3.2 add the title and the verdict.

### 4.1 Baseline template

The CSV given to Claude is the template of Section 2 plus `core_diagnosis`, copied from a cascade-match run of the same classification. Build it after Section 3.1, from `run1.csv` of the cascade:

```python
import csv

INPUT_COLUMNS = {"filename", "diagnosis_es", "diagnosis_en", "clinical_summary"}

for v in ("10", "11"):
    with open(f"cascade-match/icd{v}/run1.csv", encoding="utf-8", newline="") as f:
        core = {r["filename"]: r["core_diagnosis"] for r in csv.DictReader(f)}
    with open(f"baseline-claude/icd{v}/run1.csv", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    for row in rows:
        for c in fields:
            if c not in INPUT_COLUMNS:
                row[c] = ""
        row["core_diagnosis"] = core[row["filename"]]
    with open(f"baseline-claude/icd{v}/template.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
```

It writes `baseline-claude/icd10/template.csv` and `baseline-claude/icd11/template.csv`: 238 rows and the 16 columns of the baseline run files, in their original order. The order matters, because the prompt refers to columns F (code), K (`icd_code_complete`) and L (`category`).

### 4.2 Coding in Claude Web

For each classification and each run `i` from 1 to 10:

1. Open a new incognito chat in Claude Web. The original runs used Claude Opus 5 with reasoning set to *high*.
2. Attach `template.csv` of that classification and send the prompt in `prompts/baseline_icd10.md` or `prompts/baseline_icd11.md`, with the case count changed from 255 to 238 (the prompt was written for the 255-case runs).
3. Claude answers with the complete CSV in a code block. If the answer is cut off, write `continue`: Claude resumes from the first incomplete row without repeating the header.
4. Paste the CSV, unedited, into `baseline-claude/icd{10,11}/run{i}.csv`, replacing its content.

Within a run, all cases share the same context; nothing is shared between runs. The conversations of the original runs were not kept.

### 4.3 Official title and consistency

```bash
python baseline-claude/icd10/icd10-lookup.py
python baseline-claude/icd11/icd11-lookup.py
```

They work as described in Section 3.2.

## 5. Evaluation and statistics

These steps take the run files as they are: the archived ones (level 1) or the ones produced in Sections 3 and 4 (level 2).

### 5.1 Verify the scoring

```bash
python verify_consistency.py
```

It checks that each of the 40 run files holds exactly the 238 cases of `ground_truth.xlsx`, once each and with no empty code, and recomputes the 9,520 `consistency` verdicts with `lib/ground_truth.py`. It compares them with the stored verdicts, writes nothing, and exits with code 1 if anything differs. In a new Claude run, this is also where a missing or duplicated row would show up.

### 5.2 Statistics and Excel report

```bash
python mcnemar_paired.py         # reads the 40 runs, writes mcnemar_out/
python build_mcnemar_excel.py    # reads mcnemar_out/, writes mcnemar_four_comparisons.xlsx
```

`mcnemar_paired.py` computes coverage, selective and end-to-end accuracy per arm, and the exact McNemar tests with Holm correction and paired bootstrap intervals, per run and on the majority-vote consensus. `build_mcnemar_excel.py` only formats those results. To compare with the archived results, diff `mcnemar_out/` and the Excel report against the archived copy (Section 1.1). The absolute paths of the run folders are recorded in `mcnemar_summary.json` and in the `Sources` sheet of the Excel report, so those entries differ between machines.

### 5.3 Complementary analyses

```bash
python complementary_analyses.py     # writes analysis_out/
python check_icd11_release.py        # needs WHO API credentials (Section 1.4)
```

`complementary_analyses.py` reads the run files only: per-case category stability, cascade retrieval routes, baseline ICD-11 abstention regimes, codes without an official title and the sensitivity scenarios, with consensus tests computed by `mcnemar_paired.py`'s own functions. `check_icd11_release.py` looks up every ICD-11 reference of `ground_truth.xlsx` in MMS release 2024-01 and writes `analysis_out/icd11_reference_release_check.csv`. The outputs are described in `docs/data_dictionary.md`.
