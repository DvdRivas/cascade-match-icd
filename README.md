# cascade-match-icd

Hybrid retrieval and LLM-based semantic selection for clinical diagnosis normalization to ICD-10 and ICD-11, with physician-adjudicated reference labels and repeated-run evaluation.

This repository holds the code, reference labels, archived predictions and statistical outputs for the evaluation of **cascade-match** reported in the manuscript submitted to *Machine Learning and Knowledge Extraction* (MAKE, MDPI).

> **Status:** pre-release. Release tag and DOI will be added after the authors approve this version.

## What is evaluated

| | |
|---|---|
| Cases | 238 clinical cases from the *New England Journal of Medicine* (118 CPC, 114 ICM, 6 CPS), each ending in a single explicit final diagnosis |
| Input | `diagnosis_en`: main diagnosis + cause + patient context, as stated in the source |
| Reference | One ICD-10 and one ICD-11 code per case, assigned independently by several physicians and adjudicated on disagreement |
| Methods | `baseline-claude` (Claude Opus 5, internal knowledge only) and `cascade-match` (MedGemma 27B + Orphanet + ICD catalogues) |
| Design | 2 methods × 2 classifications × 10 runs = 40 run files, 9,520 archived predictions |

The 238 cases are the evaluation set. Cases used as few-shot examples in the cascade's disease-identification prompt (18) are excluded from it: the runs were executed on 255 cases, and the 17 of them that are prompt examples were removed afterwards, without new inference. `data/case_manifest.csv` lists every case with its inclusion status.

## Methods in brief

**cascade-match** (`cascade-match/icd10/`, `cascade-match/icd11/`): for each case, MedGemma first names the focal disease (`core_diagnosis`). The cascade then tries, in order: exact and fuzzy lookup in Orphanet's ICD alignments (with LLM validation of fuzzy hits and LLM disambiguation when a node maps to several codes), then the ICD catalogue (ICD-10 ClaML 2019 offline; ICD-11 WHO API `/search`, release 2024-01) with LLM selection among the candidates. If nothing is accepted, it abstains with `NA`.

**baseline-claude** (`baseline-claude/icd10/`, `baseline-claude/icd11/`): Claude Opus 5 in Claude Web, reasoning set to *high*, assigns one code per case from internal knowledge, or `NA`. Prompts are in `prompts/`.

Both methods are scored by the same deterministic lookup scripts (`*-lookup.py`), which add the official title and the `consistency` verdict against `ground_truth.xlsx`.

## Scoring

- Predictions and references are compared at **category level**: upper-cased and truncated at the first dot (`C22.0` → `C22`, `5A11.2` → `5A11`).
- `NA` is an **abstention**, not an exclusion: the case stays in the denominator and counts as a failure end-to-end.
- **Coverage** = emitted / eligible; **selective accuracy** = correct / emitted; **end-to-end accuracy** = correct / eligible = coverage × selective.
- Paired comparisons use the exact McNemar test with Holm correction and a paired bootstrap 95% CI (500,000 replicates, fixed seeds), per run and on the majority-vote consensus.

## Results (pooled over 10 runs, n = 238)

| Arm | Coverage % | Selective % | End-to-end % |
|---|---|---|---|
| baseline-claude ICD-10 | 99.66 | 79.60 | 79.33 |
| baseline-claude ICD-11 | 51.01 | 62.85 | 32.06 |
| cascade-match ICD-10 | 82.98 | 89.47 | 74.24 |
| cascade-match ICD-11 | 90.71 | 97.04 | 88.03 |

Full results: `mcnemar_four_comparisons.xlsx` and `mcnemar_out/`.

## Repository layout

```text
cascade-match-icd/
├── README.md, LICENSE, CITATION.cff, requirements.txt, .gitignore
├── ground_truth.xlsx            # 238 adjudicated references (read by lib/ground_truth.py)
├── baseline-claude/
│   ├── icd10/                   # icd10-lookup.py + run1..run10.csv
│   └── icd11/                   # icd11-lookup.py + run1..run10.csv
├── cascade-match/
│   ├── icd10/                   # icd-experiment.py, icd10-lookup.py + run1..run10.csv
│   └── icd11/                   # icd-experiment.py, icd11-lookup.py + run1..run10.csv
├── lib/                         # shared code: prompts, normalization, ground truth, ICD-10 index
├── mcnemar_paired.py            # statistics -> mcnemar_out/
├── build_mcnemar_excel.py       # mcnemar_out/ -> mcnemar_four_comparisons.xlsx
├── mcnemar_out/                 # per-run, consensus, paired and discordant tables
├── mcnemar_four_comparisons.xlsx
├── validacion_codigos_E.csv     # audit: codes containing "E" kept as text, checked against WHO
├── data/                        # case manifest and data notes
├── prompts/                     # full prompts of both methods
├── resources/                   # terminology resources: versions and sources
├── environment/                 # model and runtime configuration
└── docs/                        # data dictionary and reproduction guide
```

The run files sit next to the scripts that write them, and `ground_truth.xlsx` sits at the root: the scripts locate both by these relative positions.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python mcnemar_paired.py          # recomputes mcnemar_out/ from the 40 archived runs
python build_mcnemar_excel.py     # rebuilds mcnemar_four_comparisons.xlsx
```

See `docs/reproduction.md` for validation steps and for re-running inference.

## Reproducibility limits

- Recomputing the metrics from the archived predictions is exact.
- Re-running inference is not guaranteed to reproduce the same predictions. The baseline ran in Claude Web, whose model version may no longer be available, and conversations were not kept. The cascade runs at temperature 0, but the inference engine is not fully deterministic (3–4 unstable cases per arm).
- The baseline CSV given to Claude included the `core_diagnosis` column produced by the cascade's step 0.

## Data availability

`clinical_summary` and `diagnosis_en` are derived from NEJM articles. Check the redistribution terms before reusing them. Orphanet, ICD-10 ClaML and the WHO ICD-11 API are third-party resources under their own terms and are not redistributed here (see `resources/resource_manifest.csv`). The MIT license covers the code only.

## License

Code: MIT (see `LICENSE`).
