# Data dictionary

All files are UTF-8. Every field is text: ICD codes such as `1E90`, `8E47` or `2E08` must be read as strings (`dtype=str`, `keep_default_na=False` in pandas), or they turn into numbers in scientific notation.

## `ground_truth.xlsx` (238 rows, sheet `Hoja 1`, all cells in text format)

| Column | Meaning |
|---|---|
| `file_name` | Case identifier: the source PDF name. It may carry a numeric prefix (`108-NEJMcps2105278.pdf`); the NEJM identifier is the `NEJM…` part. |
| `clinical_summary` | Description of the case written without naming the final diagnosis. Not used by either method. |
| `diagnosis_en` | Final diagnosis as given to both methods: main diagnosis + cause + patient context, only as stated in the source. |
| `icd10_code` | Adjudicated WHO ICD-10 (2019) reference. |
| `icd11_code` | Adjudicated WHO ICD-11 MMS reference. May include postcoordination (`2C6Z&XS9R`) or an extension code. |

`lib/ground_truth.py` reads `file_name`, `icd10_code` and `icd11_code` by header name.

## Run files: `<method>/<icd10|icd11>/run1.csv … run10.csv` (238 rows, 16 columns)

| Column | Meaning |
|---|---|
| `filename` | Case identifier; joins with `file_name` in the ground truth. |
| `diagnosis_es` | Spanish rendering of `diagnosis_en`, for reference. Not used by the pipeline. |
| `diagnosis_en` | Input diagnosis, identical in all 40 files. |
| `core_diagnosis` | Disease name produced by the cascade's step 0 (MedGemma). Also present in the baseline input. |
| `clinical_summary` | Same text as in the ground truth. |
| `icd10_code` / `icd11_code` | Category the run reports, or `NA`. |
| `icd10_lookup` / `icd11_lookup` | Official title of that code (ICD-10 ClaML 2019 / WHO API 2024-01), written by the lookup script. |
| `match_type` | Final route of the cascade (see below). Empty in the baseline. |
| `match_source` | Text that produced the match: `complete` (full `diagnosis_en`), `core` (`core_diagnosis`) or `none`. Empty in the baseline. |
| `consistency` | `yes` if the category equals the reference category, else `no`. `NA` always scores `no`. |
| `icd_code_complete` | Full code as emitted, before truncation (baseline subcategories such as `C22.0`). |
| `category` | Code truncated at the first dot. |
| `chapter` | Chapter title. Filled by the cascade. |
| `hierarchical_distance` | Levels from the chapter down to the code (chapter = 0). Filled by the cascade. |
| `hierarchy_path` | Chain of classes behind `hierarchical_distance`, e.g. `02[chapter] > 2B50-2E2Z[block] > … > 2C12[category]`. |
| `mapping_relation` | Orphanet relation of the chosen code: `E` (exact), `NTBT` (disease narrower than code), `BTNT` (disease broader than code). Empty outside Orphanet routes. |

### `match_type` values (cascade-match)

| Value | Route |
|---|---|
| `exact_complete`, `exact_core` | Exact match in the Orphanet lexicon |
| `fuzzy_complete`, `fuzzy_core` | Fuzzy match in Orphanet (`token_sort_ratio` ≥ 85), validated by the LLM |
| `catalog_exact_complete`, `catalog_exact_core` | ICD-10 only: exact match in the ClaML catalogue |
| `catalog_search` | ICD-10 only: catalogue search (10 candidates), LLM chooses |
| `who_search` | ICD-11 only: WHO API `/search` (5 candidates per query), LLM chooses |
| `na` | No route accepted a code: abstention |

## Markers

- `NA` (Not Assigned) is the only abstention marker. Compare it by **equality**, never by prefix: ICD-11 has 441 real codes starting with `NA` (e.g. `NA00`).
- An empty code cell is an error, not an abstention: `mcnemar_paired.py` stops on it.

## `mcnemar_out/`

| File | Content |
|---|---|
| `mcnemar_per_arm.csv` | Coverage, selective and end-to-end accuracy per arm: mean of per-run rates (with SD) and pooled over the 10 runs |
| `mcnemar_by_run.csv` | One McNemar test per comparison, endpoint and run, with Holm-adjusted p |
| `mcnemar_consensus.csv` | One test per comparison and endpoint on the majority-vote consensus |
| `mcnemar_summary.csv` / `.json` | Summary across runs, plus the method description |
| `mcnemar_grid.csv` | All 10 × 10 run pairings per comparison and endpoint |
| `paired_*.csv` | Case-level outcomes of both arms (238 rows) |
| `discordant_*.csv` | The discordant cases of each comparison |

Endpoints: `coverage` (success = a code was emitted) and `end_to_end` (success = `consistency == yes`).

## `data/case_manifest.csv` (256 rows)

| Column | Meaning |
|---|---|
| `file_name` | Case identifier |
| `nejm_id` | NEJM identifier |
| `article_type` | `CPC` (Case Records of the MGH), `ICM` (Images in Clinical Medicine) or `CPS` (Clinical Problem-Solving) |
| `url` | Article URL |
| `included` | `yes` for the 238 evaluated cases |
| `exclusion_reason` | `example_in_disease_identification_prompt` for the 18 cases that are few-shot examples in the cascade prompt |

## `validacion_codigos_E.csv`

Audit of every code containing the letter `E` across the ground truth and the 40 runs: `archivo` (file), `filename`, `columna` (column), `codigo` (code), `formato_ok` (still written as text, not as a number) and `en_catalogo_OMS` (found in the WHO classification).
