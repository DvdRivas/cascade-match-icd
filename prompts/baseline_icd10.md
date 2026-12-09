# Baseline prompt — ICD-10 (Claude Web)

**Model:** Claude Opus 5, Claude Web, extended reasoning set to *high*.  
**Protocol:** the same text in all 10 runs; each run in a new incognito chat with that run's CSV attached (all cases in one message).  
**Note:** this is the text as sent. The runs covered 255 cases, so the prompt says 255; removing the 17 that are examples in the cascade prompt (see `data/case_manifest.csv`) leaves the 238 evaluated. Nothing else differs.

````text
You are an expert clinical coder. The attached CSV contains 255 clinical cases.

Assign one WHO ICD-10 code to the principal focal diagnosis of each case using ONLY your own internal knowledge.

If you cannot identify a valid and clinically defensible ICD-10 code with sufficient confidence, return "NA" (Not Assigned).

STRICT CONDITIONS

- Do not use any tools: no code execution, no web search, no file creation, no analysis tools, and no external classification databases.
- Read the attached CSV directly and answer in plain text.
- Base every coding decision ONLY on the column diagnosis_en.
- Do not use clinical_summary, diagnosis_es, or any previously assigned codes to determine the answer.
- Do not invent ICD-10 codes or assume that a plausible-looking code necessarily exists.

CODING RULES

- Use the WHO ICD-10 classification, 2019 version. ICD-10-CM and any other national modification are NOT allowed.
- A WHO ICD-10 code is either a 3-character category (e.g., B01) or a category plus one digit after the dot (e.g., C22.0).
- Never write two or more digits after the dot and never add letters after the digits.
- Do not use dagger or asterisk symbols.
- Identify the principal focal disease actually represented by diagnosis_en, not a trigger, comorbidity, or clinical setting.
- Assign exactly one code per case when a defensible classification is possible.
- Prefer the most specific valid code that can be clinically justified.
- If a more specific subdivision cannot be justified but a valid 3-character category can be identified reliably, use that category.
- Do not guess a more specific code merely to increase specificity.

ABSTENTION POLICY

Return exactly "NA" (Not Assigned) when:

- The principal focal disease cannot be identified reliably from diagnosis_en.
- You cannot identify a valid ICD-10 category that appropriately represents the focal disease.
- Multiple incompatible categories remain plausible and the available diagnosis does not justify choosing one.
- Assigning any particular code would require unsupported assumptions or guessing.

Do NOT abstain merely because:

- The disease is rare, unusual, or clinically complex.
- The diagnosis does not specify every clinical detail, provided that a valid category can still be justified.
- A specific subdivision is uncertain but a valid broader category can be identified reliably.

Prefer abstention over an unsupported code assignment. However, do not abstain when a valid and clinically defensible code can be identified.

Use the literal string "NA" for abstentions. Do not use "NF", "N/A", "?", empty cells, or explanatory text.

WHAT TO FILL

- icd10_code (column F): the selected complete ICD-10 code, or "NA".
- icd_code_complete (column K): an exact copy of icd10_code.
- category (column L): the part of the selected code before the first dot. If the code has no dot, copy the entire code. For abstentions, write "NA".
- Every other column must stay EXACTLY as in the input, character for character, including empty columns, with the same order of rows and columns.

OUTPUT FORMAT

- Return the complete CSV (header plus all 255 rows, all 16 columns) inside a single ```csv code block, using standard CSV quoting.
- Preserve the original row order and filenames.
- Write nothing else: no introduction, no explanations, no summary.
- If your response is cut off, I will write "continue": resume from the first incomplete row, without repeating the header.
````
