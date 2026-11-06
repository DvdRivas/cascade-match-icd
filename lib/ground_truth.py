"""
ground_truth.py — consistency against the expert-validated reference.

Replaces the LLM judge that icd{10,11}-lookup.py used to run. The judge asked
"does this category title encompass the diagnosis?", which is a soft measure
and, being an LLM, varies between runs: the judge's own noise ends up mixed
into the labeller's. Comparing against the reference instead makes
`consistency` deterministic given a run, so all the variance across run1..10
belongs to the labeller — which is what McNemar is meant to test.

The reference is ground_truth.xlsx, first sheet. Three columns are read:

    file_name      NEJMxxxxxxx.pdf, joined against the run's `filename`
    icd10_code     C22, D76, E85
    icd11_code     2C12, XH1VJ3, 5D00

They are located BY HEADER NAME, not by position. Fixed offsets were a bug:
a `clinical_summary` column was later inserted as the second column, which
shifted both code columns one to the right. The loader went on reading the
old positions, took `diagnosis_en` as the ICD-10 reference, and every single
comparison came back "no" — a total evaluation failure that looked like a
catastrophically bad labeller. Any further column added or reordered is now
harmless, and a missing one raises instead of silently reading its neighbour.

Comparison is at CATEGORY level on both sides: both the prediction and the
reference are truncated at the first dot before being compared. The cascade
pipeline already reports categories, but the baseline labeller emits full
subcategories (C22.0 where the reference says C22) and nothing in its flow
truncates them, since the baseline only runs the lookup script. Comparing
those verbatim scored 4% where the real figure is 77%. Truncating both sides
also makes the reference's own occasional subcategory (B35.8) reachable by a
category-level prediction, instead of being unwinnable for both arms.

An NA prediction is an ABSTENTION, not an exclusion. Every case present in
the reference is eligible and stays in the denominator; NA simply cannot
equal a real reference code, so `verdict` returns "no" for it with no special
branch. That keeps the three reported rates coherent:

    end_to_end = correct / eligible
    coverage   = emitted / eligible          (emitted = eligible - NA)
    selective  = correct / emitted           (undefined when nothing emitted)

and, with these denominators, end_to_end = coverage * selective. Dropping NA
rows instead would change the denominator between arms and make the paired
McNemar incomparable, which is exactly what the eligible-denominator rule
prevents.
"""
from pathlib import Path

from openpyxl import load_workbook

import icd_common as common

FILENAME = "ground_truth.xlsx"

# Header labels looked up in row 1, case- and space-insensitively.
HEADER_FILE, HEADER_10, HEADER_11 = "file_name", "icd10_code", "icd11_code"


def default_path(script_dir: Path) -> Path:
    """run-eval/ground_truth.xlsx, two levels above <flow>/<version>/."""
    return script_dir.resolve().parents[1] / FILENAME


def _columns(sheet) -> dict:
    """
    {header: column index} for the three columns that are read.

    Raises when one is absent: reading a neighbouring column instead is the
    failure this function exists to prevent, and it is invisible in the
    output — every row simply comes back wrong.
    """
    found = {}
    for column in range(1, sheet.max_column + 1):
        label = str(sheet.cell(1, column).value or "").strip().lower()
        if label in (HEADER_FILE, HEADER_10, HEADER_11) and label not in found:
            found[label] = column

    if missing := {HEADER_FILE, HEADER_10, HEADER_11} - set(found):
        present = [str(sheet.cell(1, c).value or "")
                   for c in range(1, sheet.max_column + 1)
                   if sheet.cell(1, c).value]
        raise KeyError(
            f"{FILENAME}: missing column(s) {sorted(missing)} in row 1. "
            f"Headers present: {present}")
    return found


def load(path: Path) -> dict:
    """{file_name: {"10": code, "11": code}} from the first sheet."""
    sheet = load_workbook(path, data_only=True).worksheets[0]
    columns = _columns(sheet)
    col_file = columns[HEADER_FILE]
    col_10, col_11 = columns[HEADER_10], columns[HEADER_11]

    last = max(r for r in range(2, sheet.max_row + 1)
               if sheet.cell(r, col_file).value)
    return {
        str(sheet.cell(r, col_file).value).strip(): {
            "10": _category(sheet.cell(r, col_10).value),
            "11": _category(sheet.cell(r, col_11).value),
        }
        for r in range(2, last + 1)
    }


def _norm(value) -> str:
    return str(value or "").strip().upper()


def _category(value) -> str:
    """Normalized and truncated to its category, the level both sides use."""
    return common.truncate_code(_norm(value))


def verdict(code: str, reference: str) -> str:
    """
    "yes" when the run's code matches the reference at category level.

    The prediction is truncated here, not upstream: the CSV keeps whatever
    the labeller wrote (C22.0 stays C22.0, which is worth seeing in the
    paired output) while the comparison happens at the level both sides
    actually share. `reference` arrives already truncated by the loader.

    NA needs no branch: it is a non-empty string carrying no dot, so it
    survives truncation unchanged and no reference code can equal it.
    """
    code = _category(code)
    return "yes" if code and code == reference else "no"


def evaluate(rows: list, reference: dict, version: str, overwrite: bool,
             max_rows: int | None) -> dict:
    """
    Write `consistency` in place over the rows, returning the statistics.

    An NA row means the pipeline emitted no code. It is evaluated like any
    other eligible row and lands on "no", because the reference always holds
    a real code. `na` is counted separately only to report coverage; it never
    removes the row from the denominator.

    A row whose filename is absent from the reference is NOT eligible: it
    gets "" and is counted as unmatched, out of every rate.
    """
    stats = {"yes": 0, "no": 0, "na": 0, "unmatched": 0, "kept": 0}
    candidates = rows if max_rows is None else rows[:max_rows]

    for row in candidates:
        if not overwrite and (row.get("consistency") or "").strip():
            stats["kept"] += 1
            continue

        name = (row.get("filename") or "").strip()
        if name not in reference:
            row["consistency"] = ""
            stats["unmatched"] += 1
            continue

        code = (row.get(f"icd{version}_code") or "").strip()
        if common.is_na(code):
            stats["na"] += 1

        result = verdict(code, reference[name][version])
        row["consistency"] = result
        stats[result] += 1

    return stats


def rates(stats: dict) -> dict:
    """
    The three rates of the protocol, over the eligible cases.

    `selective` is None when nothing was emitted: correct/0 is undefined, not
    zero, and printing 0.0% there would read as "emitted codes, all wrong".
    """
    eligible = stats["yes"] + stats["no"]
    emitted = eligible - stats["na"]
    return {
        "eligible": eligible,
        "emitted": emitted,
        "end_to_end": stats["yes"] / eligible if eligible else None,
        "coverage": emitted / eligible if eligible else None,
        "selective": stats["yes"] / emitted if emitted else None,
    }


def _pct(value) -> str:
    return "  undefined" if value is None else f"{value * 100:9.1f}%"


def print_stats(stats: dict, version: str) -> None:
    r = rates(stats)
    divisor = max(r["eligible"], 1)
    print(f"── Consistency icd{version}_code vs ground truth ─────────")
    print(f"  Eligible cases             : {r['eligible']}")
    print(f"  Correct       (yes)        : {stats['yes']} "
          f"({stats['yes'] / divisor * 100:.1f}%)")
    print(f"  Incorrect     (no)         : {stats['no']} "
          f"({stats['no'] / divisor * 100:.1f}%)")
    print(f"  of which NA (abstention)   : {stats['na']}")
    for key, label in (("unmatched", "No match in the reference"),
                       ("kept", "Kept (already judged)")):
        if stats[key]:
            print(f"  {label:<27}: {stats[key]}")
    print(f"  {'':-<27}   {'':->11}")
    print(f"  {'End-to-end accuracy':<27}: {_pct(r['end_to_end'])}"
          f"   {stats['yes']}/{r['eligible']}")
    print(f"  {'Coverage':<27}: {_pct(r['coverage'])}"
          f"   {r['emitted']}/{r['eligible']}")
    print(f"  {'Selective accuracy':<27}: {_pct(r['selective'])}"
          f"   {stats['yes']}/{r['emitted']}")
    print("────────────────────────────────────────────────────────\n")
