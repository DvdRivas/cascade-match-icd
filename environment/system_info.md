# System information

| Item | Value |
|---|---|
| Python | 3.13 (original runs) |
| Library versions of the original runs | Not recorded. `numpy 2.5.3` and `openpyxl 3.1.5` reproduce `mcnemar_out/` exactly. |
| Cascade inference | MedGemma 27B (`medgemma-27b-it`, Q4_K_XL) served by LM Studio on a local machine |
| Baseline inference | Claude Web (Claude Opus 5, reasoning *high*) |
| Run dates | Coding: 3 November 2026. Lookup and consistency: 4 November 2026. |
| Hardware of the LM Studio host | TODO: RTX 6000 Pro Blackwell 96GB, Ubuntu 24.04 and LM Studio version 0.4.18-1|

Model and pipeline settings are in `model_config.json`.
