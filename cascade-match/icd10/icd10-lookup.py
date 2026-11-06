"""
icd10-lookup.py — reverse process of icd-experiment.py (ICD-10).

Two phases over each run's CSV:

  1. Reverse lookup, deterministic and offline: icd10_code -> official title,
     written to icd10_lookup. An NA row has no title to resolve.
  2. Consistency, deterministic: icd10_code against the expert-validated
     ground_truth.xlsx, yes / no, written to consistency.

Phase 2 used to be an LLM judge ("does this title encompass the diagnosis?").
It is now a literal comparison against the reference, so `consistency` no
longer carries the judge's own run-to-run noise and the variance across
run1..10 belongs entirely to the labeller. Neither phase needs LM Studio.

Titles come from the same ClaML catalogue that assigned the codes, which
guarantees the two phases agree and removes the network entirely — the WHO
ICD-10 API has no /codeinfo (404) and answers in English only.

The judge sees the title of `category`, the level the pipeline actually
reports, so the title is always broader than the diagnosis by construction.
The prompt says so explicitly; otherwise the model would mark everything as
inconsistent for lack of specificity.

Configuration lives in the CONFIG block below. Rows already processed are
redone by default; --keep leaves them as they are.

Usage:
    python icd10-lookup.py [--keep]
"""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from tqdm import tqdm

import ground_truth as gt
import icd_common as common
from icd10_index import CLAML_FILENAME, ICD10Index
from run_logger import RunLogger

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────

WORKERS = 8                # threads resolving codes
N_RUNS = 10
MAX_ROWS = None            # set to an int to process only the first N rows

SKIP_CONSISTENCY = False   # True = reverse lookup only, no evaluation

CLAML_PATH: str | None = None
GROUND_TRUTH_PATH: str | None = None   # located automatically when None

SCRIPT_DIR = Path(__file__).resolve().parent
LOG_PATH = SCRIPT_DIR / "lookup-runs.log"     # separate from the experiment log
LOGGING_ENABLED = True

COLUMNS = ["filename", "diagnosis_es", "diagnosis_en", "clinical_summary",
           "icd10_code", "icd_code_complete", "category", "chapter",
           "hierarchical_distance", "hierarchy_path", "mapping_relation",
           "icd10_lookup", "consistency"]



# ─────────────────────────────────────────────────────────────────────────────
# PHASE 1 — reverse lookup
# ─────────────────────────────────────────────────────────────────────────────

def resolve_row(row: dict, index: ICD10Index) -> str:
    """
    Fill icd10_lookup for one row; return the outcome for the statistics.

    Titles prefer ClaML's long form, which carries the parent context
    ("Malignant neoplasm: Liver cell carcinoma" rather than just "Liver cell
    carcinoma") — the extra context is what the auditor needs.
    """
    code = (row.get("icd10_code") or "").strip()
    if not code:
        row["icd10_lookup"] = ""
        return "no_code"

    if common.is_na(code):
        # No lookup to perform: NA names no entity. The marker is echoed so
        # the column reads as a deliberate abstention rather than a title
        # that failed to resolve, which is what an empty cell would suggest.
        row["icd10_lookup"] = common.NA_CODE
        return "na"

    if title := index.title(code):
        row["icd10_lookup"] = title
        return "resolved"

    row["icd10_lookup"] = ""
    return "unresolved"



# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def _select(rows: list, column: str, overwrite: bool) -> list:
    """Rows holding a code whose `column` is still empty, unless overwriting."""
    candidates = rows if MAX_ROWS is None else rows[:MAX_ROWS]
    return [r for r in candidates
            if (r.get("icd10_code") or "").strip()
            and (overwrite or not (r.get(column) or "").strip())]


def process_csv(csv_path: str, index: ICD10Index, reference: dict,
                overwrite: bool) -> None:
    rows, fieldnames = common.read_csv_robust(csv_path, COLUMNS)
    if not rows:
        print(f"[CSV] {csv_path} has no data rows.\n")
        return

    pending = _select(rows, "icd10_lookup", overwrite)
    with_code = sum(1 for r in rows if (r.get("icd10_code") or "").strip())
    print(f"[CSV] {len(rows)} rows | {with_code} with icd10_code | "
          f"{len(pending)} to resolve")
    if not overwrite and with_code > len(pending):
        print(f"[CSV] {with_code - len(pending)} already had a lookup "
              f"(drop --keep to redo them)")
    print()

    stats = {"resolved": 0, "na": 0, "unresolved": 0, "no_code": 0}
    if pending:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            outcomes = list(tqdm(
                pool.map(lambda r: resolve_row(r, index), pending),
                total=len(pending), desc="Resolving codes", unit="row"))
        for outcome in outcomes:
            stats[outcome] += 1
    else:
        print("[CSV] Reverse lookup: nothing to do.\n")

    eval_stats = None
    if not SKIP_CONSISTENCY:
        print(f"\n[GT]  Evaluating against the ground truth\n")
        eval_stats = gt.evaluate(rows, reference, "10", overwrite,
                                 MAX_ROWS)

    common.write_csv(csv_path, rows, fieldnames)
    _print_stats(len(pending), stats)
    if eval_stats:
        gt.print_stats(eval_stats, "10")


def _print_stats(processed: int, stats: dict) -> None:
    if processed:
        divisor = max(processed, 1)
        print("── Reverse lookup statistics ───────────────────────────")
        print(f"  Processed                  : {processed}")
        for key, label in (("resolved", "Resolved (catalogue)"),
                           ("na", "NA (not assigned)"),
                           ("unresolved", "Unresolved")):
            print(f"  {label:<27}: {stats[key]} "
                  f"({stats[key] / divisor * 100:.1f}%)")
        print("────────────────────────────────────────────────────────\n")
        if stats["unresolved"]:
            print(f"[!] {stats['unresolved']} codes could not be resolved — "
                  f"usually codes that do not exist as an entity of their own.\n")


def find_run_csvs() -> list[str]:
    paths = [SCRIPT_DIR / f"run{i}.csv" for i in range(1, N_RUNS + 1)]
    if missing := [p.name for p in paths if not p.exists()]:
        print(f"[CSV] Notice: not found {missing}")
    return [str(p) for p in paths if p.exists()]


def run_lookup(csv_paths: list[str], index: ICD10Index, reference: dict,
               overwrite: bool, logger: RunLogger) -> None:
    for position, csv_path in enumerate(csv_paths, 1):
        logger.run_header(position, len(csv_paths), csv_path)
        process_csv(csv_path, index, reference, overwrite)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ICD-10 reverse lookup: code -> official title, then "
                    "consistency against the ground truth.")
    parser.add_argument("--keep", action="store_true",
                        help="Leave rows that already have icd10_lookup/"
                             "consistency; by default they are redone")
    args = parser.parse_args()
    overwrite = not args.keep

    reference_path = (Path(GROUND_TRUTH_PATH) if GROUND_TRUTH_PATH
                      else gt.default_path(SCRIPT_DIR))
    if not SKIP_CONSISTENCY and not reference_path.is_file():
        print(f"[ERROR] {gt.FILENAME} not found at {reference_path}.")
        return
    reference = {} if SKIP_CONSISTENCY else gt.load(reference_path)
    if reference:
        print(f"[GT]  Reference: {len(reference)} rows from {reference_path}\n")

    csv_paths = find_run_csvs()
    if not csv_paths:
        print(f"[ERROR] No run{{1..{N_RUNS}}}.csv in {SCRIPT_DIR}")
        return
    print(f"[CSV] Iterative execution: {len(csv_paths)} runs found\n")

    index = ICD10Index.load(CLAML_PATH)
    if index is None:
        print(f"[ERROR] {CLAML_FILENAME} not found near {SCRIPT_DIR}. "
              f"There is no way to resolve the codes.")
        return
    print(f"[ICD-10] Catalogue: {len(index)} classes | version {index.version}")
    print(f"[ICD-10] Source: {index.source}\n")

    with RunLogger(LOG_PATH, enabled=LOGGING_ENABLED) as logger:
        logger.session_header({
            "phase": "reverse lookup + ground truth",
            "icd version": "ICD-10",
            "consistency": "(skipped)" if SKIP_CONSISTENCY else "ground truth",
            "ground truth": str(reference_path),
            "reference rows": len(reference),
            "runs": len(csv_paths),
            "rows per run": MAX_ROWS if MAX_ROWS is not None else "all",
            "workers": WORKERS,
            "overwrite": overwrite,
            "catalogue": f"{len(index)} classes, version {index.version}",
            "catalogue source": index.source,
        })
        run_lookup(csv_paths, index, reference, overwrite, logger)


if __name__ == "__main__":
    main()
