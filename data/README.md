# Data

## Evaluation set

- **238 cases** from the *New England Journal of Medicine*: 118 CPC, 114 ICM and 6 CPS. Each case ends in a single explicit final diagnosis.
- **Reference:** `../ground_truth.xlsx`. It stays at the repository root because `lib/ground_truth.py` looks for it two levels above each run folder.
- **Run files:** next to the scripts that produced them, in `../baseline-claude/` and `../cascade-match/`.

## Case manifest

`case_manifest.csv` lists the 238 evaluated cases and the 18 cases that are few-shot examples in the cascade's disease-identification prompt (`prompts/disease_identification.md`), which are excluded from evaluation. For each case it gives the NEJM identifier, article type, URL and inclusion status.

## How the reference was built

- From each article, `diagnosis_en` (main diagnosis + cause + patient context, only as stated in the source) and `clinical_summary` (the case without naming the final diagnosis) were extracted.
- Several physicians assigned one ICD-10 and one ICD-11 code per case independently; disagreements were resolved by adjudication.
- References were checked against the WHO ICD-11 ↔ ICD-10 conversion tables (`10To11MapToOneCategory`, `11To10MapToOneCategory`).
- Only the adjudicated reference is released.

## Licensing

`clinical_summary` and `diagnosis_en` are derived from NEJM articles. Their redistribution terms must be checked before reuse. The case identifiers, URLs and ICD codes can be used to rebuild the evaluation from the original articles.
