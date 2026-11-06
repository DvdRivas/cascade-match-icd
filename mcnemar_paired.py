#!/usr/bin/env python3
"""
mcnemar_paired.py — paired comparisons across the four arms (exact McNemar).

Every NEJM case appears in every arm, so each comparison is PAIRED: the case
is its own control and what is tested is whether two arms disagree
asymmetrically.

Four comparisons, of two different kinds:

    classification   same method, ICD-10 vs ICD-11
        baseline_icd10 vs baseline_icd11
        cascade_icd10  vs cascade_icd11
    method           same classification, baseline vs cascade
        baseline_icd10 vs cascade_icd10
        baseline_icd11 vs cascade_icd11

The distinction matters when reading the result. A method comparison asks
which pipeline codes better: same case, same task, same reference column. A
classification comparison asks something else — the reference column changes
(C vs D of the ground truth), the taxonomy changes and so does granularity —
so a difference there says one classification is easier to assign for that
method, not that one method won. The Interpretation text differs accordingly.

Endpoints
    Coverage      1 = a code was emitted, 0 = NA, an ABSTENTION
    End-to-end    1 = consistency == "yes", 0 = a FAILURE, reached either by
                  a wrong code or by abstaining

    The two endpoints mean different things by 0, and the outputs name them
    accordingly (see OUTCOME_LABELS): under coverage a 0 is the arm choosing
    not to code a case, which is a decision rather than an error; under
    end-to-end a 0 is the case ending uncoded, however that happened. The
    statistics are blind to the distinction — McNemar sees the same binary
    vectors either way — but a reader is not, and calling an abstention a
    "fail" in the coverage table misreads what that table measures.

    Every case in the reference is eligible for both endpoints and stays in
    the denominator; NA is an abstention, never an exclusion. Dropping NA
    rows would change N between arms and break the pairing McNemar depends
    on, which is precisely why the marker is evaluated rather than skipped.

    Coverage is still the secondary endpoint: it counts whether a code was
    produced, not whether it was right. An arm that emits a code for every
    case scores a perfect coverage while being wrong throughout, so coverage
    bounds the end-to-end figure from above and explains it, but on its own
    certifies neither clinical validity nor syntactic correctness. If one arm
    turns out never to abstain, b is 0 by construction in every comparison
    against it and the test degenerates into counting the other arm's NA —
    worth checking in the output before reading anything into that cell.

Contingency, arm A first and arm B second
    a = both succeed          b = A fails,    B succeeds
    c = A succeeds, B fails   d = both fail
    delta = mean(B - A) = (b - c) / N, so a positive delta favours B.

Aggregating the 10 runs
    The runs share the same cases, so stacking them into 2610 observations
    would inflate the sample tenfold. Each run is analysed as its own
    complete experiment and the results are summarised across runs by the
    MEAN EFFECT and its range, never by a mean p-value: p-values do not
    average, the mean of ten p is the p of nothing. Significance is reported
    as how many of the ten runs reach it.

    For a single defensible pooled figure, the consensus row aggregates each
    case by majority vote across the ten runs and runs one McNemar on that.
    It is the only line in the output that carries one p for a whole
    comparison.

    Pairing run i of arm A with run i of arm B is natural within a
    classification comparison — it is one execution. Across methods the index
    means nothing in common, so for those the full 10x10 grid of pairings is
    reported as well, to show the headline does not hinge on the diagonal.

Multiplicity
    Holm within each run, across the four comparisons, separately per
    endpoint. A run is one complete experiment, so that is the family. The
    80 tests are not corrected jointly: the runs are not independent.

Outputs, all under OUT_DIR:
    mcnemar_by_run.csv          every comparison x run x endpoint
    mcnemar_per_arm.csv         per arm, unpaired: n, NA, emitted, correct
                                and the coverage / selective / end-to-end
                                rates those three counts imply
    mcnemar_summary.csv         per comparison: mean effect, range, k/10
    mcnemar_consensus.csv       majority-vote aggregate, one test each
    mcnemar_grid.csv            10x10 pairings, method comparisons only
    paired_<comparison>.csv     one row per case, both arms side by side
    discordant_<comparison>.csv only the cases where the arms disagree
    mcnemar_summary.json        everything above, for the workbook

Configuration lives in the CONFIG block below. Nothing is downloaded.

Dependencies: numpy
Usage:        python mcnemar_paired.py
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent

ARMS = {
    "baseline_icd10": {"dir": BASE_DIR / "baseline-claude" / "icd10", "version": "10"},
    "baseline_icd11": {"dir": BASE_DIR / "baseline-claude" / "icd11", "version": "11"},
    "cascade_icd10":  {"dir": BASE_DIR / "cascade-match" / "icd10",   "version": "10"},
    "cascade_icd11":  {"dir": BASE_DIR / "cascade-match" / "icd11",   "version": "11"},
}

# (key, arm A, arm B, kind). Kind drives how the result is worded.
COMPARISONS = [
    ("baseline_icd10_vs_icd11",   "baseline_icd10", "baseline_icd11", "classification"),
    ("cascade_icd10_vs_icd11",    "cascade_icd10",  "cascade_icd11",  "classification"),
    ("icd10_baseline_vs_cascade", "baseline_icd10", "cascade_icd10",  "method"),
    ("icd11_baseline_vs_cascade", "baseline_icd11", "cascade_icd11",  "method"),
]

FILE_PATTERN = "run{run}.csv"
N_RUNS = 10

BOOTSTRAP = 500_000
SEED = 42
ALPHA = 0.05

OUT_DIR = BASE_DIR / "mcnemar_out"

ENDPOINTS = ("coverage", "end_to_end")

# Abstention marker written by the pipelines. Kept as a literal rather than
# imported from lib/icd_common.py so this script stays runnable on its own,
# with nothing but numpy and the run CSVs. Compared with equality, never
# with a prefix test — see is_coverage_success.
NA_CODE = "NA"

# How a 1 and a 0 are NAMED, per endpoint. The statistics are identical
# either way — McNemar sees the same binary vectors — but the two endpoints
# mean different things by 0 and saying "fail" for both misreads one of them.
#
# Under coverage, 0 is an ABSTENTION: the arm declined to emit a code. That
# is a decision, not an error; whether it was the right decision is what the
# end-to-end endpoint answers. Under end-to-end, 0 IS a failure: the arm
# either emitted a wrong code or abstained, and both leave the case uncoded.
#
# A 0 must still count as 0 in coverage, because Coverage = emitted /
# eligible by definition. Excluding abstentions from their own denominator
# would pin coverage at 100% for every arm.
OUTCOME_LABELS = {
    "coverage": {1: "emitted", 0: NA_CODE},
    "end_to_end": {1: "correct", 0: "wrong"},
}


@dataclass
class McNemarResult:
    comparison: str
    kind: str
    arm_a: str
    arm_b: str
    endpoint: str
    run: object                  # int, or "consensus"
    n: int
    a_both_success: int
    b_a_fail_b_success: int
    c_a_success_b_fail: int
    d_both_fail: int
    discordant: int
    success_a: int
    success_b: int
    paired_difference_pp: float
    ci95_low_pp: float
    ci95_high_pp: float
    exact_mcnemar_p: float
    holm_p: float = float("nan")
    significant_holm: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# I/O
# ─────────────────────────────────────────────────────────────────────────────

def read_csv_robust(path: Path) -> list[dict[str, str]]:
    """
    Read a CSV trying UTF-8 then the usual Windows fallbacks.

    An empty file decodes fine under the first encoding, so it is reported as
    empty rather than falling through every encoding and blaming the codec.
    """
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            with path.open("r", encoding=encoding, newline="") as f:
                rows = list(csv.DictReader(f))
            if not rows:
                raise ValueError(f"{path} decoded as {encoding} but has no data rows")
            return rows
        except UnicodeDecodeError as e:
            last_error = e
    raise RuntimeError(f"Could not decode {path}: {last_error}")


def run_path(arm: str, run: int) -> Path:
    path = ARMS[arm]["dir"] / FILE_PATTERN.format(run=run)
    if not path.exists():
        raise FileNotFoundError(f"{arm}: missing {path}")
    return path


def write_csv(path: Path, rows: Iterable[dict[str, object]]) -> None:
    rows = list(rows)
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


# ─────────────────────────────────────────────────────────────────────────────
# VALIDATION AND OUTCOMES
# ─────────────────────────────────────────────────────────────────────────────

def code_column(arm: str) -> str:
    return f"icd{ARMS[arm]['version']}_code"


def validate_rows(rows: list[dict[str, str]], arm: str, run: int) -> None:
    """Pairing is by filename, so it must exist, be non-empty and unique."""
    needed = {"filename", "consistency", code_column(arm)}
    if missing := needed - set(rows[0]):
        raise KeyError(f"{arm} run {run}: missing columns {sorted(missing)}")

    filenames = [r["filename"].strip() for r in rows]
    if any(not f for f in filenames):
        raise ValueError(f"{arm} run {run}: empty filename")
    if len(filenames) != len(set(filenames)):
        raise ValueError(f"{arm} run {run}: duplicated filenames")

    # An empty code cell and an NA are not the same thing, but both would
    # score 0 coverage. One is a half-finished pipeline, the other a result.
    # Failing here keeps an unfinished run from quietly depressing coverage
    # and being read as an arm that abstains a lot.
    column = code_column(arm)
    if blank := [r["filename"].strip() for r in rows
                 if not (r.get(column) or "").strip()]:
        raise ValueError(
            f"{arm} run {run}: {len(blank)} rows have an empty {column} "
            f"(e.g. {blank[:3]}). An abstention must be written as "
            f"{NA_CODE!r}; an empty cell means the run never finished.")

    # N_eligible is the ground truth's case set. This script never opens the
    # ground truth — it reads the runs alone — so it recognises an ineligible
    # row by the mark the evaluation leaves on one: a blank `consistency`,
    # written when the filename was absent from the reference.
    #
    # Such a row would otherwise join n while being unable to ever be
    # correct, quietly lowering end-to-end accuracy with no visible cause.
    # Both arms carrying the same stray row passes the align() check too, so
    # this is the only place it surfaces.
    if stray := [r["filename"].strip() for r in rows
                 if (r.get("consistency") or "").strip().lower()
                 not in ("yes", "no")]:
        raise ValueError(
            f"{arm} run {run}: {len(stray)} rows have no consistency verdict "
            f"(e.g. {stray[:3]}). Those cases are absent from the ground "
            f"truth, so they are not eligible and must not sit in N. Drop "
            f"them from the run, or add them to the reference.")


def is_coverage_success(row: dict[str, str], code_col: str) -> bool:
    """
    A code was emitted, i.e. the cell is anything other than the NA marker.

    A False here is an ABSTENTION, not a mistake — see OUTCOME_LABELS. The
    arm declined to code the case; whether declining was right is the
    end-to-end endpoint's question, not this one's.

    The comparison is EQUALITY, deliberately. ICD-11 chapter 22 contains 441
    real codes that begin with "NA" — NA00 "Superficial injury of head" and
    its whole subtree — so a startswith() test would classify every injury
    code as an abstention and collapse the ICD-11 arms' coverage. No real
    code is exactly "NA", which is what makes equality the safe test.

    Emptiness is not handled here: validate_rows already rejected it.
    """
    return (row.get(code_col) or "").strip().upper() != NA_CODE


def is_e2e_success(row: dict[str, str]) -> bool:
    """
    The emitted code matched the reference. A False here IS a failure: the
    case ended uncoded, whether through a wrong code or an abstention.
    """
    return (row.get("consistency") or "").strip().lower() == "yes"


def label(endpoint: str, value: int) -> str:
    """Readable name for an outcome, so no output calls an abstention a fail."""
    return OUTCOME_LABELS[endpoint][int(value)]


# ─────────────────────────────────────────────────────────────────────────────
# STATISTICS
# ─────────────────────────────────────────────────────────────────────────────

def exact_mcnemar_p(b: int, c: int) -> float:
    """
    Two-sided exact McNemar: 2 * P[X <= min(b, c)] with X ~ Binomial(b+c, 0.5).

    Exact rather than chi-square because the discordant count is small; the
    asymptotic version is unreliable below ~25 discordant pairs. Concordant
    pairs carry no information about the difference and drop out.
    """
    n = b + c
    if n == 0:
        return 1.0
    lower_tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / (2 ** n)
    return min(1.0, 2.0 * lower_tail)


def paired_bootstrap_ci(b: int, c: int, n: int, n_bootstrap: int, seed: int,
                        alpha: float = ALPHA) -> tuple[float, float]:
    """
    Percentile bootstrap CI for the mean of paired differences in {-1, 0, +1}.

    Resampling n cases with replacement and averaging their differences is
    exactly a multinomial draw over the three possible values, so the counts
    are sampled directly instead of materialising an (n_bootstrap x n) index
    matrix. Same distribution, orders of magnitude less work — which is what
    makes 500k replicates affordable across all 80 analyses.
    """
    if n == 0:
        raise ValueError("Empty comparison")
    rng = np.random.default_rng(seed)
    counts = rng.multinomial(n, [b / n, c / n, (n - b - c) / n], size=n_bootstrap)
    boot = (counts[:, 0] - counts[:, 1]) / n
    low, high = np.quantile(boot, [alpha / 2, 1 - alpha / 2])
    return float(low), float(high)


def contingency(xa: np.ndarray, xb: np.ndarray) -> tuple[int, int, int, int]:
    """(a, b, c, d) with arm A first and arm B second."""
    return (int(np.sum((xa == 1) & (xb == 1))),
            int(np.sum((xa == 0) & (xb == 1))),
            int(np.sum((xa == 1) & (xb == 0))),
            int(np.sum((xa == 0) & (xb == 0))))


def analyze(comparison: str, kind: str, arm_a: str, arm_b: str, endpoint: str,
            run: object, xa: np.ndarray, xb: np.ndarray,
            seed: int) -> McNemarResult:
    a, b, c, d = contingency(xa, xb)
    n = len(xa)
    delta = (b - c) / n
    low, high = paired_bootstrap_ci(b, c, n, BOOTSTRAP, seed)

    return McNemarResult(
        comparison=comparison, kind=kind, arm_a=arm_a, arm_b=arm_b,
        endpoint=endpoint, run=run, n=n,
        a_both_success=a, b_a_fail_b_success=b, c_a_success_b_fail=c,
        d_both_fail=d, discordant=b + c,
        success_a=a + c, success_b=a + b,
        paired_difference_pp=100 * delta,
        ci95_low_pp=100 * low, ci95_high_pp=100 * high,
        exact_mcnemar_p=exact_mcnemar_p(b, c))


def holm(results: list[McNemarResult]) -> None:
    """
    Holm-Bonferroni within one family, writing holm_p back onto the results.

    The family is one run's four comparisons for one endpoint. Correcting all
    80 tests together would be wrong: the ten runs are repeated measurements
    of the same cases, not independent experiments.
    """
    order = sorted(range(len(results)), key=lambda i: results[i].exact_mcnemar_p)
    m = len(order)
    running = 0.0
    for rank, index in enumerate(order):
        adjusted = min(1.0, (m - rank) * results[index].exact_mcnemar_p)
        running = max(running, adjusted)      # enforce monotonicity
        results[index].holm_p = running
        results[index].significant_holm = running < ALPHA


# ─────────────────────────────────────────────────────────────────────────────
# PAIRING
# ─────────────────────────────────────────────────────────────────────────────

def load_arm(arm: str, run: int) -> dict[str, dict[str, str]]:
    rows = read_csv_robust(run_path(arm, run))
    validate_rows(rows, arm, run)
    return {r["filename"].strip(): r for r in rows}


def align(by_name_a: dict, by_name_b: dict, label: str) -> list[str]:
    if set(by_name_a) != set(by_name_b):
        only_a = sorted(set(by_name_a) - set(by_name_b))[:5]
        only_b = sorted(set(by_name_b) - set(by_name_a))[:5]
        raise ValueError(f"{label}: filename sets differ. "
                         f"Only A={only_a}, only B={only_b}")
    return sorted(by_name_a)


def outcome_vectors(by_name: dict, filenames: list[str],
                    code_col: str) -> tuple[np.ndarray, np.ndarray]:
    coverage = np.fromiter((is_coverage_success(by_name[f], code_col)
                            for f in filenames), dtype=np.int8, count=len(filenames))
    e2e = np.fromiter((is_e2e_success(by_name[f]) for f in filenames),
                      dtype=np.int8, count=len(filenames))
    return coverage, e2e


def paired_rows(filenames: list[str], by_a: dict, by_b: dict, arm_a: str,
                arm_b: str, vectors: dict) -> list[dict[str, object]]:
    col_a, col_b = code_column(arm_a), code_column(arm_b)
    rows = []
    for i, filename in enumerate(filenames):
        ra, rb = by_a[filename], by_b[filename]
        row = {
            "filename": filename,
            "diagnosis_en": ra.get("diagnosis_en") or rb.get("diagnosis_en") or "",
            f"{arm_a}_code": ra.get(col_a, ""),
            f"{arm_b}_code": rb.get(col_b, ""),
            f"{arm_a}_consistency": ra.get("consistency", ""),
            f"{arm_b}_consistency": rb.get("consistency", ""),
        }
        for endpoint in ENDPOINTS:
            va, vb = vectors[endpoint]
            row[f"{endpoint}_{arm_a}"] = int(va[i])
            row[f"{endpoint}_{arm_b}"] = int(vb[i])
            # Spelled out beside the 0/1 so a reader scanning the file sees
            # "NA" where the arm abstained rather than a bare 0 that looks
            # like a wrong answer.
            row[f"{endpoint}_{arm_a}_status"] = label(endpoint, va[i])
            row[f"{endpoint}_{arm_b}_status"] = label(endpoint, vb[i])
            row[f"{endpoint}_diff"] = int(vb[i] - va[i])
        rows.append(row)
    return rows


def pair(arm_a: str, run_a: int, arm_b: str, run_b: int):
    """Align two arms by filename and derive both endpoints' outcome vectors."""
    by_a, by_b = load_arm(arm_a, run_a), load_arm(arm_b, run_b)
    filenames = align(by_a, by_b, f"{arm_a}#{run_a} vs {arm_b}#{run_b}")
    cov_a, e2e_a = outcome_vectors(by_a, filenames, code_column(arm_a))
    cov_b, e2e_b = outcome_vectors(by_b, filenames, code_column(arm_b))
    vectors = {"coverage": (cov_a, cov_b), "end_to_end": (e2e_a, e2e_b)}
    return filenames, by_a, by_b, vectors


def arm_precision(arm: str) -> dict[str, object]:
    """
    Per-arm breakdown of the n eligible cases, averaged over the runs.

    The paired tests answer "which arm is better"; they never say how either
    arm behaved on its own. This does: of n eligible cases, how many were
    abstained (NA), how many carried an emitted code (m), and how many of
    those m were correct. From those three counts come the agreed rates:

        coverage  = m / n           abstention = 1 - coverage
        selective = correct / m     end_to_end = correct / n

    Both aggregations are reported, because they answer different questions
    and only one of them satisfies the identity exactly:

      mean_*    the rate computed per run, then averaged, with its SD. This
                is what shows run-to-run behaviour: a mean coverage of 95%
                reads differently when the runs sit at 94-96 than when they
                swing 80-100.
      pooled_*  the rate computed once from the summed counts. This is the
                figure to quote, because end_to_end = coverage * selective
                holds on it exactly.

    They are not interchangeable. Coverage has a constant denominator (n), so
    its two forms agree. Selective accuracy does not: its denominator m is
    the emitted count, which varies between runs, so the mean of the per-run
    ratios is not the ratio of the sums, and the identity drifts by a few
    hundredths of a point on the averaged form. Small, but it is the kind of
    discrepancy that costs an afternoon when the three numbers in a table do
    not quite multiply out.
    """
    version = ARMS[arm]["version"]
    counts, rates = [], {"coverage": [], "selective": [], "end_to_end": []}

    for run in range(1, N_RUNS + 1):
        rows = list(load_arm(arm, run).values())
        n = len(rows)
        emitted = sum(is_coverage_success(r, code_column(arm)) for r in rows)
        correct = sum(is_e2e_success(r) for r in rows)

        # A row cannot be correct without having emitted a code: NA never
        # equals a reference. If this trips, consistency and the code column
        # disagree and selective accuracy would exceed 1.
        if bad := [r["filename"] for r in rows
                   if is_e2e_success(r)
                   and not is_coverage_success(r, code_column(arm))]:
            raise ValueError(
                f"{arm} run {run}: {len(bad)} rows are marked consistent "
                f"while holding {NA_CODE} (e.g. {bad[:3]}). An abstention "
                f"cannot match the reference — re-run the lookup.")

        counts.append((n, n - emitted, emitted, correct))
        rates["coverage"].append(emitted / n if n else float("nan"))
        rates["selective"].append(correct / emitted if emitted else float("nan"))
        rates["end_to_end"].append(correct / n if n else float("nan"))

    array = np.array(counts, dtype=float)
    n_eligible = int(array[0, 0])
    if len({int(v) for v in array[:, 0]}) != 1:
        raise ValueError(f"{arm}: the runs do not share one case count")

    summary = {"arm": arm, "icd_version": version, "runs": N_RUNS,
               "n_eligible": n_eligible}
    for index, name in enumerate(("na", "emitted", "correct"), start=1):
        column = array[:, index]
        summary[f"mean_{name}"] = round(float(np.mean(column)), 2)
        summary[f"min_{name}"] = int(np.min(column))
        summary[f"max_{name}"] = int(np.max(column))

    for name in ("coverage", "selective", "end_to_end"):
        values = np.array(rates[name], dtype=float)
        summary[f"{name}_pct"] = round(float(np.nanmean(values)) * 100, 2)
        summary[f"{name}_sd_pct"] = round(
            float(np.nanstd(values, ddof=1)) * 100, 2) if len(values) > 1 else 0.0

    # Pooled over all runs: the form on which the identity is exact.
    total_n, _, total_emitted, total_correct = array.sum(axis=0)
    summary["pooled_coverage_pct"] = round(total_emitted / total_n * 100, 2)
    summary["pooled_selective_pct"] = (
        round(total_correct / total_emitted * 100, 2) if total_emitted else None)
    summary["pooled_end_to_end_pct"] = round(total_correct / total_n * 100, 2)
    summary["abstention_pct"] = round(100 - summary["pooled_coverage_pct"], 2)
    return summary


def consensus_vectors(arm: str) -> tuple[list[str], dict[str, np.ndarray]]:
    """
    Majority vote per case across the ten runs, per endpoint.

    Ties — five successes and five failures — resolve to failure, the
    conservative direction: a case the method only gets right half the time
    is not a case it gets right.
    """
    per_run = []
    filenames = None
    for run in range(1, N_RUNS + 1):
        by_name = load_arm(arm, run)
        names = sorted(by_name)
        if filenames is None:
            filenames = names
        elif names != filenames:
            raise ValueError(f"{arm}: run {run} has a different case set")
        per_run.append(outcome_vectors(by_name, filenames, code_column(arm)))

    out = {}
    for index, endpoint in enumerate(ENDPOINTS):
        stacked = np.vstack([v[index] for v in per_run])
        out[endpoint] = (stacked.sum(axis=0) > N_RUNS / 2).astype(np.int8)
    return filenames, out


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def summarise(results: list[McNemarResult]) -> dict[str, object]:
    """Mean effect and its range across runs; significance as a count, not a mean."""
    effects = [r.paired_difference_pp for r in results]
    first = results[0]
    return {
        "comparison": first.comparison, "kind": first.kind,
        "arm_a": first.arm_a, "arm_b": first.arm_b,
        "endpoint": first.endpoint, "runs": len(results), "n": first.n,
        "mean_b": round(float(np.mean([r.b_a_fail_b_success for r in results])), 2),
        "mean_c": round(float(np.mean([r.c_a_success_b_fail for r in results])), 2),
        "mean_success_a": round(float(np.mean([r.success_a for r in results])), 2),
        "mean_success_b": round(float(np.mean([r.success_b for r in results])), 2),
        "mean_difference_pp": round(float(np.mean(effects)), 4),
        "sd_difference_pp": round(float(np.std(effects, ddof=1)), 4) if len(effects) > 1 else 0.0,
        "min_difference_pp": round(float(np.min(effects)), 4),
        "max_difference_pp": round(float(np.max(effects)), 4),
        "median_p": round(float(np.median([r.exact_mcnemar_p for r in results])), 8),
        "runs_significant_raw": sum(r.exact_mcnemar_p < ALPHA for r in results),
        "runs_significant_holm": sum(r.significant_holm for r in results),
    }


def interpret(kind: str, arm_a: str, arm_b: str, mean_pp: float,
              k_holm: int, runs: int) -> str:
    if k_holm == 0:
        return "No significant difference in any run after Holm."
    favoured = arm_b if mean_pp > 0 else arm_a
    strength = f"significant in {k_holm}/{runs} runs after Holm"
    if kind == "method":
        return f"Paired advantage favouring {favoured} ({strength})."
    return (f"{favoured} is the easier assignment for this method "
            f"({strength}); not a verdict on either method.")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    per_run: list[McNemarResult] = []
    by_run_family: dict[tuple[int, str], list[McNemarResult]] = {}

    print("Per-run analyses")
    for run in range(1, N_RUNS + 1):
        for key, arm_a, arm_b, kind in COMPARISONS:
            filenames, by_a, by_b, vectors = pair(arm_a, run, arm_b, run)
            for endpoint in ENDPOINTS:
                xa, xb = vectors[endpoint]
                result = analyze(key, kind, arm_a, arm_b, endpoint, run, xa, xb,
                                 SEED + run * 100 + len(endpoint))
                per_run.append(result)
                by_run_family.setdefault((run, endpoint), []).append(result)

            if run == 1:
                rows = paired_rows(filenames, by_a, by_b, arm_a, arm_b, vectors)
                write_csv(OUT_DIR / f"paired_{key}.csv", rows)
                write_csv(OUT_DIR / f"discordant_{key}.csv",
                          [r for r in rows
                           if any(r[f"{e}_diff"] for e in ENDPOINTS)])
        print(f"  run {run}/{N_RUNS} done")

    for family in by_run_family.values():
        holm(family)

    # Summary across runs, one line per comparison and endpoint.
    summaries = []
    for key, arm_a, arm_b, kind in COMPARISONS:
        for endpoint in ENDPOINTS:
            subset = [r for r in per_run
                      if r.comparison == key and r.endpoint == endpoint]
            row = summarise(subset)
            row["interpretation"] = interpret(
                kind, arm_a, arm_b, row["mean_difference_pp"],
                row["runs_significant_holm"], row["runs"])
            summaries.append(row)

    # Per-arm behaviour, independent of any pairing: what each arm did with
    # the n eligible cases before being contrasted with anything.
    print("Per-arm precision")
    per_arm = [arm_precision(arm) for arm in ARMS]

    # Consensus: the only line carrying one p for a whole comparison.
    print("Consensus (majority vote across runs)")
    consensus_cache = {arm: consensus_vectors(arm) for arm in ARMS}
    consensus: list[McNemarResult] = []
    for key, arm_a, arm_b, kind in COMPARISONS:
        names_a, vec_a = consensus_cache[arm_a]
        names_b, vec_b = consensus_cache[arm_b]
        if names_a != names_b:
            raise ValueError(f"{key}: case sets differ between arms")
        for endpoint in ENDPOINTS:
            consensus.append(analyze(key, kind, arm_a, arm_b, endpoint,
                                     "consensus", vec_a[endpoint], vec_b[endpoint],
                                     SEED + 999))
    for endpoint in ENDPOINTS:
        holm([r for r in consensus if r.endpoint == endpoint])

    # 10x10 grid: method comparisons only, where the run index is arbitrary.
    print("10x10 grid (method comparisons)")
    grid = []
    for key, arm_a, arm_b, kind in COMPARISONS:
        if kind != "method":
            continue
        for run_a in range(1, N_RUNS + 1):
            for run_b in range(1, N_RUNS + 1):
                _, _, _, vectors = pair(arm_a, run_a, arm_b, run_b)
                for endpoint in ENDPOINTS:
                    xa, xb = vectors[endpoint]
                    a, b, c, d = contingency(xa, xb)
                    grid.append({
                        "comparison": key, "endpoint": endpoint,
                        "run_a": run_a, "run_b": run_b,
                        "b": b, "c": c, "discordant": b + c,
                        "difference_pp": round(100 * (b - c) / len(xa), 4),
                        "exact_mcnemar_p": exact_mcnemar_p(b, c)})
        print(f"  {key} done")

    write_csv(OUT_DIR / "mcnemar_by_run.csv", [asdict(r) for r in per_run])
    write_csv(OUT_DIR / "mcnemar_per_arm.csv", per_arm)
    write_csv(OUT_DIR / "mcnemar_summary.csv", summaries)
    write_csv(OUT_DIR / "mcnemar_consensus.csv", [asdict(r) for r in consensus])
    write_csv(OUT_DIR / "mcnemar_grid.csv", grid)

    payload = {
        "method": {
            "pair_key": "filename",
            "coverage_success": "a code was emitted: the cell is not NA",
            "e2e_success": "consistency == yes; no and NA treated as failure",
            "outcome_labels": {endpoint: {str(k): v for k, v in labels.items()}
                               for endpoint, labels in OUTCOME_LABELS.items()},
            "zero_means": "Under coverage a 0 is an abstention (NA), not an "
                          "error: the arm declined to code the case. Under "
                          "end-to-end a 0 is a failure, reached either by a "
                          "wrong code or by abstaining. A 0 still counts as "
                          "0 in coverage, since coverage is emitted/eligible "
                          "by definition.",
            "per_arm_rates": "coverage = m/n, selective = correct/m, "
                             "end_to_end = correct/n, abstention = 1 - "
                             "coverage, where n is the eligible cases, m the "
                             "emitted codes. Computed per run, then averaged "
                             "with their spread.",
            "mcnemar": "exact two-sided binomial conditional on b+c",
            "paired_effect": "mean(B - A) = (b - c) / N; positive favours B",
            "ci95": "paired percentile bootstrap, multinomial over the three "
                    "difference values",
            "bootstrap_replicates": BOOTSTRAP,
            "seed": SEED,
            "aggregation": "Each run analysed separately; summarised by mean "
                           "effect and range. p-values are NOT averaged — "
                           "significance is reported as a count of runs. The "
                           "consensus row is the single pooled test.",
            "consensus": "Majority vote per case across the 10 runs; ties "
                         "resolve to failure.",
            "multiplicity": f"Holm within each run across the {len(COMPARISONS)} "
                            f"comparisons, per endpoint. alpha={ALPHA}.",
            "coverage_caveat": "Coverage counts whether a code was emitted, "
                               "not whether it was right: an arm that always "
                               "emits scores a perfect coverage while being "
                               "wrong throughout. It bounds end-to-end from "
                               "above and explains it, but certifies neither "
                               "clinical validity nor syntactic correctness. "
                               "If an arm never abstains, b is 0 by "
                               "construction against it and the test only "
                               "counts the other arm's NA — check the b and c "
                               "columns before reading that cell.",
        },
        "arms": {name: {"dir": str(spec["dir"]), "version": spec["version"]}
                 for name, spec in ARMS.items()},
        "comparisons": [{"key": k, "arm_a": a, "arm_b": b, "kind": kind}
                        for k, a, b, kind in COMPARISONS],
        "summary": summaries,
        "per_arm": per_arm,
        "consensus": [asdict(r) for r in consensus],
        "by_run": [asdict(r) for r in per_run],
        "grid": grid,
    }
    (OUT_DIR / "mcnemar_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nPer-arm precision over the {per_arm[0]['n_eligible']} eligible "
          f"cases (counts: mean of {N_RUNS} runs; rates: pooled)")
    print(f"{'arm':<18}{'n':>5}{'NA':>8}{'emitted':>9}{'correct':>9}"
          f"{'coverage':>10}{'selective':>11}{'end-to-end':>12}")
    for row in per_arm:
        print(f"{row['arm']:<18}{row['n_eligible']:>5}"
              f"{row['mean_na']:>8.1f}{row['mean_emitted']:>9.1f}"
              f"{row['mean_correct']:>9.1f}"
              f"{row['pooled_coverage_pct']:>9.1f}%"
              f"{row['pooled_selective_pct']:>10.1f}%"
              f"{row['pooled_end_to_end_pct']:>11.1f}%")
    print("  NA = abstained, not a wrong answer. selective = correct/emitted, "
          "end-to-end = correct/n.")
    print("  Rates are pooled, so end-to-end = coverage x selective exactly; "
          "mcnemar_per_arm.csv also carries the per-run means and their SD.")

    print(f"\n{'comparison':<28}{'endpoint':<12}{'mean Δpp':>10}"
          f"{'k/10 Holm':>11}  interpretation")
    for row in summaries:
        print(f"{row['comparison']:<28}{row['endpoint']:<12}"
              f"{row['mean_difference_pp']:>10.2f}"
              f"{row['runs_significant_holm']:>7}/{row['runs']:<4}"
              f"  {row['interpretation']}")
    print(f"\nOutputs written to: {OUT_DIR}")


if __name__ == "__main__":
    main()
