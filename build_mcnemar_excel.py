#!/usr/bin/env python3
"""
build_mcnemar_excel.py — one traceability workbook for the four comparisons.

Nine sheets: the headline summary, the per-arm precision breakdown, the single
pooled consensus test, the 2x2 tables, every discordant case, the per-run
detail, the 10x10 pairing grid, the method and the sources. The point is that
a reader can go from a reported figure down to the individual cases that
produced it without leaving the file.

Outcome wording comes from the payload, never from this file: under the
coverage endpoint a 0 is an abstention (NA) rather than a failure, and the
2x2 headers and the discordant sheet say so.

This script reads ONLY what mcnemar_paired.py wrote under RESULTS_DIR; it
never opens the run CSVs. Change the input data without re-running that script
first and the workbook will silently report the previous figures.

Nothing here is recomputed: every number comes from the summary JSON. The only
things decided locally are the conditional formatting thresholds.

Dependencies: openpyxl
Usage:        python build_mcnemar_excel.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent
RESULTS_DIR = BASE_DIR / "mcnemar_out"
OUTPUT_PATH = BASE_DIR / "mcnemar_four_comparisons.xlsx"

NAVY, TEAL, LIGHT_BLUE, GRAY = "17365D", "0F766E", "D9EAF7", "F3F4F6"
WHITE, DARK, BORDER_GRAY = "FFFFFF", "1F2937", "CBD5E1"
GREEN, AMBER = "DCFCE7", "FEF3C7"

TITLE_FILL = PatternFill("solid", fgColor=NAVY)
TITLE_FONT = Font(bold=True, color=WHITE, size=15)
SECTION_FILL = PatternFill("solid", fgColor=TEAL)
SECTION_FONT = Font(bold=True, color=WHITE)
HEADER_FILL = PatternFill("solid", fgColor=LIGHT_BLUE)
HEADER_FONT = Font(bold=True, color=DARK)
LABEL_FILL = PatternFill("solid", fgColor=GRAY)
LABEL_FONT = Font(bold=True)

_side = Side(style="thin", color=BORDER_GRAY)
THIN_BORDER = Border(left=_side, right=_side, top=_side, bottom=_side)
WRAP_TOP = Alignment(wrap_text=True, vertical="top")
CENTER_WRAP = Alignment(horizontal="center", vertical="top", wrap_text=True)

SIGNIFICANCE_LEVEL = 0.05


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        print(f"[WARN] {path.name} not found; its sheet will be left empty.")
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def banner(ws, row: int, width: int, text: str, *, section: bool = False) -> None:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=width)
    cell = ws.cell(row=row, column=1, value=text)
    cell.fill = SECTION_FILL if section else TITLE_FILL
    cell.font = SECTION_FONT if section else TITLE_FONT
    cell.alignment = Alignment(vertical="center")


def header_row(ws, row: int, values: list[str]) -> None:
    for column, value in enumerate(values, start=1):
        cell = ws.cell(row=row, column=column, value=value)
        cell.fill, cell.font, cell.alignment = HEADER_FILL, HEADER_FONT, CENTER_WRAP
        cell.border = THIN_BORDER


def data_rows(ws, start_row: int, matrix: list[list], *,
              border: bool = True) -> int:
    for offset, values in enumerate(matrix):
        for column, value in enumerate(values, start=1):
            cell = ws.cell(row=start_row + offset, column=column, value=value)
            cell.alignment = WRAP_TOP
            if border:
                cell.border = THIN_BORDER
    return start_row + len(matrix) - 1 if matrix else start_row - 1


def label_block(ws, start_row: int, pairs: list[tuple[str, object]]) -> int:
    for offset, (label, value) in enumerate(pairs):
        row = start_row + offset
        left = ws.cell(row=row, column=1, value=label)
        left.fill, left.font = LABEL_FILL, LABEL_FONT
        left.border, left.alignment = THIN_BORDER, WRAP_TOP
        right = ws.cell(row=row, column=2, value=value)
        right.border, right.alignment = THIN_BORDER, WRAP_TOP
    return start_row + len(pairs) - 1


def set_widths(ws, widths: dict[str, int]) -> None:
    for column, width in widths.items():
        ws.column_dimensions[column].width = width


def number_format(ws, cell_range: str, fmt: str) -> None:
    for row in ws[cell_range]:
        for cell in row:
            cell.number_format = fmt


def to_number(value, decimal: bool):
    if value in ("", None):
        return ""
    try:
        return float(value) if decimal else int(float(value))
    except (TypeError, ValueError):
        return value


def p_formatting(ws, cell_range: str) -> None:
    """Green below the threshold, amber at or above it."""
    ws.conditional_formatting.add(cell_range, CellIsRule(
        operator="lessThan", formula=[str(SIGNIFICANCE_LEVEL)],
        fill=PatternFill("solid", fgColor=GREEN), font=Font(bold=True)))
    ws.conditional_formatting.add(cell_range, CellIsRule(
        operator="greaterThanOrEqual", formula=[str(SIGNIFICANCE_LEVEL)],
        fill=PatternFill("solid", fgColor=AMBER)))


# ─────────────────────────────────────────────────────────────────────────────
# SHEETS
# ─────────────────────────────────────────────────────────────────────────────

def sheet_summary(wb: Workbook, payload: dict) -> None:
    ws = wb.active
    ws.title = "Summary"
    summary = payload["summary"]

    banner(ws, 1, 14, "Paired McNemar — four comparisons")
    label_block(ws, 3, [
        ("Statistical unit", "NEJM case, paired by filename"),
        ("Cases", summary[0]["n"] if summary else ""),
        ("Runs per arm", summary[0]["runs"] if summary else ""),
        ("Aggregation", payload["method"]["aggregation"]),
        ("Multiplicity", payload["method"]["multiplicity"]),
        ("Effect", payload["method"]["paired_effect"]),
    ])

    banner(ws, 10, 14, "Across the runs: mean effect and its spread",
           section=True)
    header_row(ws, 11, [
        "Comparison", "Kind", "Endpoint", "Arm A", "Arm B", "mean b",
        "mean c", "mean successes A", "mean successes B", "mean Δ (pp)",
        "SD Δ", "min Δ", "max Δ", "Significant runs (Holm)"])

    matrix = [[
        r["comparison"], r["kind"], r["endpoint"], r["arm_a"], r["arm_b"],
        r["mean_b"], r["mean_c"], r["mean_success_a"], r["mean_success_b"],
        r["mean_difference_pp"], r["sd_difference_pp"],
        r["min_difference_pp"], r["max_difference_pp"],
        f"{r['runs_significant_holm']}/{r['runs']}"] for r in summary]
    last = data_rows(ws, 12, matrix)
    if matrix:
        number_format(ws, f"F12:M{last}", "0.00")

    row = last + 2
    banner(ws, row, 14, "Interpretation", section=True)
    header_row(ws, row + 1, ["Comparison", "Endpoint", "Reading"])
    data_rows(ws, row + 2, [[r["comparison"], r["endpoint"], r["interpretation"]]
                            for r in summary])

    row = row + 2 + len(summary) + 1
    banner(ws, row, 14, "Caveat on the coverage endpoint", section=True)
    data_rows(ws, row + 1, [[payload["method"]["coverage_caveat"]]], border=False)
    ws.cell(row=row + 1, column=1).alignment = WRAP_TOP
    ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 3,
                   end_column=14)

    set_widths(ws, {"A": 30, "B": 15, "C": 13, "D": 18, "E": 18, "F": 10,
                    "G": 10, "H": 18, "I": 18, "J": 12, "K": 10, "L": 10,
                    "M": 10, "N": 22})


def sheet_consensus(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Consensus")
    rows = payload["consensus"]

    banner(ws, 1, 13, "Consensus: majority vote per case across the runs")
    data_rows(ws, 3, [[
        "This is the only pooled test in the workbook. Each case is reduced to "
        "its majority outcome across the runs (ties resolve to failure) and a "
        "single McNemar is run on the result. Everywhere else, significance is "
        "reported as a count of runs — p-values cannot be averaged."]],
        border=False)
    ws.merge_cells(start_row=3, start_column=1, end_row=5, end_column=13)
    ws.cell(row=3, column=1).alignment = WRAP_TOP

    header_row(ws, 7, [
        "Comparison", "Kind", "Endpoint", "N", "successes A", "successes B",
        "a", "b", "c", "d", "Δ (pp)", "Exact p", "Holm p"])
    matrix = [[
        r["comparison"], r["kind"], r["endpoint"], r["n"], r["success_a"],
        r["success_b"], r["a_both_success"], r["b_a_fail_b_success"],
        r["c_a_success_b_fail"], r["d_both_fail"],
        r["paired_difference_pp"], r["exact_mcnemar_p"], r["holm_p"]]
        for r in rows]
    last = data_rows(ws, 8, matrix)
    if matrix:
        number_format(ws, f"K8:K{last}", "0.00")
        number_format(ws, f"L8:M{last}", "0.00E+00")
        p_formatting(ws, f"L8:M{last}")

    set_widths(ws, {"A": 30, "B": 15, "C": 13, "D": 8, "E": 13, "F": 13,
                    "G": 8, "H": 8, "I": 8, "J": 8, "K": 11, "L": 14, "M": 14})


def outcome_names(payload: dict, endpoint: str) -> tuple[str, str]:
    """
    (name for 1, name for 0) for an endpoint, as mcnemar_paired defined them.

    Taken from the payload rather than hardcoded, so the two scripts cannot
    drift apart on what a 0 is called. Under coverage a 0 is an abstention,
    not a failure, and the 2x2 header has to say so.
    """
    labels = payload["method"].get("outcome_labels", {}).get(endpoint, {})
    return labels.get("1", "ok"), labels.get("0", "fail")


def sheet_tables(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Contingency_2x2")
    banner(ws, 1, 10, "Consensus 2x2 tables")

    row = 3
    for result in payload["consensus"]:
        arm_a, arm_b = result["arm_a"], result["arm_b"]
        endpoint = result["endpoint"]
        yes, no = outcome_names(payload, endpoint)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        cell = ws.cell(row=row, column=1,
                       value=f"{result['comparison']} — {endpoint}")
        cell.fill, cell.font = SECTION_FILL, SECTION_FONT

        n, success_a, success_b = result["n"], result["success_a"], result["success_b"]
        table = [
            ["", f"{arm_b} {yes}", f"{arm_b} {no}", f"{arm_a} total"],
            [f"{arm_a} {yes}", result["a_both_success"],
             result["c_a_success_b_fail"], success_a],
            [f"{arm_a} {no}", result["b_a_fail_b_success"],
             result["d_both_fail"], n - success_a],
            [f"{arm_b} total", success_b, n - success_b, n],
        ]
        for offset, values in enumerate(table):
            for column, value in enumerate(values, start=1):
                cell = ws.cell(row=row + 1 + offset, column=column, value=value)
                cell.border, cell.alignment = THIN_BORDER, CENTER_WRAP
                if offset == 0 or column == 1:
                    cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        row += 7

    for column in range(1, 6):
        ws.column_dimensions[get_column_letter(column)].width = 22


def sheet_per_arm(wb: Workbook, payload: dict) -> None:
    """
    How each arm behaved on its own, before any pairing.

    The paired tests say which arm wins; they never say what either arm
    actually did. This sheet splits the n eligible cases into abstentions and
    emitted codes, and the emitted codes into right and wrong, which is the
    chain the three agreed rates are built from.
    """
    ws = wb.create_sheet("Per_arm")
    rows = payload.get("per_arm", [])

    banner(ws, 1, 13, "Per-arm precision — unpaired")
    data_rows(ws, 3, [[
        "Of n eligible cases, how many the arm abstained on (NA), how many "
        "it emitted a code for (m), and how many of those m were correct. "
        "coverage = m/n · selective = correct/m · end-to-end = correct/n · "
        "abstention = 1 - coverage. NA is an abstention, not a wrong answer: "
        "it leaves the selective-accuracy denominator, never the end-to-end "
        "one. Counts are the mean across runs; the rates are POOLED over all "
        "runs, which is the form on which end-to-end = coverage x selective "
        "holds exactly. The SD columns describe the per-run rates, whose "
        "averages drift from the pooled figure by a few hundredths because "
        "selective accuracy has a denominator that varies between runs."]],
        border=False)
    ws.merge_cells(start_row=3, start_column=1, end_row=5, end_column=13)
    ws.cell(row=3, column=1).alignment = WRAP_TOP

    header_row(ws, 7, [
        "Arm", "ICD", "Runs", "n eligible", "mean NA", "mean emitted (m)",
        "mean correct", "Coverage %", "Selective %", "End-to-end %",
        "Abstention %", "SD coverage", "SD selective"])
    matrix = [[
        r["arm"], r["icd_version"], r["runs"], r["n_eligible"],
        r["mean_na"], r["mean_emitted"], r["mean_correct"],
        r["pooled_coverage_pct"], r["pooled_selective_pct"],
        r["pooled_end_to_end_pct"], r["abstention_pct"],
        r["coverage_sd_pct"], r["selective_sd_pct"]] for r in rows]
    last = data_rows(ws, 8, matrix)
    if matrix:
        number_format(ws, f"E8:G{last}", "0.0")
        number_format(ws, f"H8:M{last}", "0.00")

    row = last + 2
    banner(ws, row, 13, "Spread of the counts across runs", section=True)
    header_row(ws, row + 1, ["Arm", "NA min", "NA max", "emitted min",
                             "emitted max", "correct min", "correct max"])
    data_rows(ws, row + 2, [[
        r["arm"], r["min_na"], r["max_na"], r["min_emitted"],
        r["max_emitted"], r["min_correct"], r["max_correct"]] for r in rows])

    set_widths(ws, {"A": 20, "B": 7, "C": 7, "D": 12, "E": 11, "F": 18,
                    "G": 14, "H": 12, "I": 13, "J": 14, "K": 14, "L": 13,
                    "M": 13})


def sheet_discordant(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Discordant_run1")
    columns = ["comparison", "filename", "diagnosis_en", "code_a", "code_b",
               "consistency_a", "consistency_b", "coverage_a", "coverage_b",
               "coverage_diff", "e2e_a", "e2e_b", "e2e_diff"]

    banner(ws, 1, len(columns), "Discordant cases — run 1 of each arm")
    data_rows(ws, 2, [[
        "The coverage and end-to-end columns carry the spelled-out outcome: "
        "under coverage, 'NA' means the arm abstained, not that it answered "
        "wrongly. The diff columns stay numeric (arm B minus arm A) so they "
        "remain sortable."]], border=False)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=13)
    ws.cell(row=2, column=1).alignment = WRAP_TOP
    header_row(ws, 3, columns)

    matrix = []
    for comparison in payload["comparisons"]:
        key, arm_a, arm_b = comparison["key"], comparison["arm_a"], comparison["arm_b"]
        for r in read_csv(RESULTS_DIR / f"discordant_{key}.csv"):
            matrix.append([
                key, r.get("filename", ""), r.get("diagnosis_en", ""),
                r.get(f"{arm_a}_code", ""), r.get(f"{arm_b}_code", ""),
                r.get(f"{arm_a}_consistency", ""), r.get(f"{arm_b}_consistency", ""),
                r.get(f"coverage_{arm_a}_status", ""),
                r.get(f"coverage_{arm_b}_status", ""),
                to_number(r.get("coverage_diff"), False),
                r.get(f"end_to_end_{arm_a}_status", ""),
                r.get(f"end_to_end_{arm_b}_status", ""),
                to_number(r.get("end_to_end_diff"), False)])
    data_rows(ws, 4, matrix)

    ws.freeze_panes = "A4"
    set_widths(ws, {"A": 30, "B": 26, "C": 44, "D": 14, "E": 14, "F": 15,
                    "G": 15, "H": 13, "I": 13, "J": 14, "K": 11, "L": 11,
                    "M": 11})


def sheet_by_run(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("By_run")
    columns = ["comparison", "kind", "endpoint", "run", "n", "a_both_success",
               "b_a_fail_b_success", "c_a_success_b_fail", "d_both_fail",
               "discordant", "success_a", "success_b", "paired_difference_pp",
               "ci95_low_pp", "ci95_high_pp", "exact_mcnemar_p", "holm_p",
               "significant_holm"]

    banner(ws, 1, len(columns),
           "Per-run detail (runs share the same cases, so they are not independent)")
    header_row(ws, 3, columns)

    decimal = {"paired_difference_pp", "ci95_low_pp", "ci95_high_pp",
               "exact_mcnemar_p", "holm_p"}
    text = {"comparison", "kind", "endpoint", "significant_holm"}
    matrix = [[r.get(c) if c in text else to_number(r.get(c), c in decimal)
               for c in columns] for r in payload["by_run"]]
    last = data_rows(ws, 4, matrix)
    if matrix:
        number_format(ws, f"M4:O{last}", "0.00")
        number_format(ws, f"P4:Q{last}", "0.00E+00")
        p_formatting(ws, f"P4:Q{last}")

    ws.freeze_panes = "E4"
    set_widths(ws, {"A": 30, "B": 15, "C": 13, "D": 7, "E": 7, "F": 16,
                    "G": 20, "H": 20, "I": 13, "J": 12, "K": 12, "L": 12,
                    "M": 16, "N": 14, "O": 14, "P": 15, "Q": 15, "R": 16})


def sheet_grid(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Grid_10x10")
    columns = ["comparison", "endpoint", "run_a", "run_b", "b", "c",
               "discordant", "difference_pp", "exact_mcnemar_p"]

    banner(ws, 1, len(columns), "All pairings — method comparisons only")
    data_rows(ws, 3, [[
        "Within a classification comparison, run i of both arms is the same "
        "execution, so the diagonal is the natural pairing. Across methods the "
        "run index means nothing in common, so every pairing is shown: if the "
        "headline held only on the diagonal, it would not be a result."]],
        border=False)
    ws.merge_cells(start_row=3, start_column=1, end_row=5, end_column=9)
    ws.cell(row=3, column=1).alignment = WRAP_TOP

    header_row(ws, 7, columns)
    decimal = {"difference_pp", "exact_mcnemar_p"}
    text = {"comparison", "endpoint"}
    matrix = [[r.get(c) if c in text else to_number(r.get(c), c in decimal)
               for c in columns] for r in payload["grid"]]
    last = data_rows(ws, 8, matrix)
    if matrix:
        number_format(ws, f"H8:H{last}", "0.00")
        number_format(ws, f"I8:I{last}", "0.00E+00")
        p_formatting(ws, f"I8:I{last}")

    ws.freeze_panes = "A8"
    set_widths(ws, {"A": 30, "B": 13, "C": 9, "D": 9, "E": 8, "F": 8,
                    "G": 12, "H": 15, "I": 16})


def sheet_method(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Methodology")
    method = payload["method"]
    banner(ws, 1, 2, "Methodology")
    label_block(ws, 3, [
        ("Pairing", f"By {method['pair_key']}"),
        ("Coverage success", method["coverage_success"]),
        ("End-to-end success", method["e2e_success"]),
        ("What a 0 means", method.get("zero_means", "")),
        ("Per-arm rates", method.get("per_arm_rates", "")),
        ("McNemar", method["mcnemar"]),
        ("Effect", method["paired_effect"]),
        ("95% CI", method["ci95"]),
        ("Bootstrap", f"{method['bootstrap_replicates']} resamples; "
                      f"seed={method['seed']}"),
        ("Aggregation", method["aggregation"]),
        ("Consensus", method["consensus"]),
        ("Multiplicity", method["multiplicity"]),
        ("Coverage caveat", method["coverage_caveat"]),
        ("Comparison kinds",
         "method = same classification, two pipelines: a difference is a "
         "verdict on the pipelines. classification = same pipeline, ICD-10 vs "
         "ICD-11: the reference column, taxonomy and granularity all change, "
         "so a difference says which classification is easier to assign, not "
         "which pipeline is better."),
    ])
    set_widths(ws, {"A": 22, "B": 110})


def sheet_sources(wb: Workbook, payload: dict) -> None:
    ws = wb.create_sheet("Sources")
    banner(ws, 1, 4, "Sources")
    header_row(ws, 3, ["Arm", "ICD version", "Folder", "Used in"])

    used = {}
    for comparison in payload["comparisons"]:
        for arm in (comparison["arm_a"], comparison["arm_b"]):
            used.setdefault(arm, []).append(comparison["key"])

    data_rows(ws, 4, [[name, spec["version"], spec["dir"],
                       ", ".join(used.get(name, []))]
                      for name, spec in payload["arms"].items()])
    set_widths(ws, {"A": 22, "B": 14, "C": 60, "D": 60})


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    summary_path = RESULTS_DIR / "mcnemar_summary.json"
    if not summary_path.exists():
        print(f"[ERROR] {summary_path} not found. Run mcnemar_paired.py first.")
        return

    payload = json.loads(summary_path.read_text(encoding="utf-8"))

    wb = Workbook()
    sheet_summary(wb, payload)
    sheet_per_arm(wb, payload)
    sheet_consensus(wb, payload)
    sheet_tables(wb, payload)
    sheet_discordant(wb, payload)
    sheet_by_run(wb, payload)
    sheet_grid(wb, payload)
    sheet_method(wb, payload)
    sheet_sources(wb, payload)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUTPUT_PATH)
    print(f"Excel saved to: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
