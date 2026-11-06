"""
icd11-lookup.py — reverse process of icd-experiment.py (ICD-11).

Two phases over each run's CSV:

  1. Reverse lookup: icd11_code -> official title, written to icd11_lookup.
     An NA row has no title to resolve.
  2. Consistency, deterministic: icd11_code against the expert-validated
     ground_truth.xlsx, yes / no, written to consistency.

Phase 2 used to be an LLM judge ("does this title encompass the diagnosis?").
It is now a literal comparison against the reference, so `consistency` no
longer carries the judge's own run-to-run noise and the variance across
run1..10 belongs entirely to the labeller. LM Studio is no longer needed;
phase 1 still reaches the WHO API for the titles.

Titles come from the WHO ICD-11 API: /codeinfo yields the entity URI, which
is then followed for its official title, with a /search lookup restricted to
the code as fallback. Unlike the ICD-10 folder this phase needs the network.

The judge sees the title of `category`, the level the pipeline actually
reports, so the title is always broader than the diagnosis by construction.
The prompt says so explicitly; otherwise the model would mark everything as
inconsistent for lack of specificity.

Configuration lives in the CONFIG block below. Rows already processed are
redone by default; --keep leaves them as they are.

Usage:
    python icd11-lookup.py [--keep]
"""

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from tqdm import tqdm

import requests
import urllib3

import ground_truth as gt
import icd_common as common
from run_logger import RunLogger

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────

WORKERS = 8                # threads resolving codes
N_RUNS = 10
MAX_ROWS = None            # set to an int to process only the first N rows

SKIP_CONSISTENCY = False   # True = reverse lookup only, no evaluation

GROUND_TRUTH_PATH: str | None = None   # located automatically when None

WHO_CLIENT_ID = os.environ.get(
    "WHO_CLIENT_ID",
    "00da56ea-0fe1-465e-b830-61cb0add2173_2741cb3a-0cd6-4977-af95-6258be8bd99a")
WHO_CLIENT_SECRET = os.environ.get(
    "WHO_CLIENT_SECRET", "h1MrlyMGBnGt7Q6kAnSpq8/1s18FkkzPboT7MIaim7o=")

SCRIPT_DIR = Path(__file__).resolve().parent
LOG_PATH = SCRIPT_DIR / "lookup-runs.log"     # separate from the experiment log
LOGGING_ENABLED = True

COLUMNS = ["filename", "diagnosis_es", "diagnosis_en", "clinical_summary",
           "icd11_code", "icd_code_complete", "category", "chapter",
           "hierarchical_distance", "hierarchy_path", "mapping_relation",
           "icd11_lookup", "consistency"]



# ─────────────────────────────────────────────────────────────────────────────
# WHO ICD-11 API — code -> official title
# ─────────────────────────────────────────────────────────────────────────────

class WHOLookupClient:
    """
    Resolves an ICD-11 code to its official title.

    /codeinfo returns the entity URI (`stemId`), which is then followed for
    the title; a /search restricted to the code covers the cases where
    /codeinfo has no entry. Titles are requested in English, matching
    diagnosis_en and the rest of the pipeline.

    Results are memoised per code: that is deterministic reference data, so
    unlike a per-diagnosis cache it cannot couple one run to the next.
    """

    TOKEN_URL = "https://icdaccessmanagement.who.int/connect/token"
    BASE_URL = "https://id.who.int/icd/release/11/2024-01/mms"
    CODEINFO_URL = f"{BASE_URL}/codeinfo"
    SEARCH_URL = f"{BASE_URL}/search"
    LANG = "en"

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token = None
        self.session = requests.Session()
        self._titles: dict[str, str] = {}
        self._lock = Lock()

    def authenticate(self) -> bool:
        if not self.client_id or not self.client_secret:
            print("[WHO] No credentials. Set WHO_CLIENT_ID and "
                  "WHO_CLIENT_SECRET.\n")
            return False
        try:
            response = self.session.post(
                self.TOKEN_URL,
                data={"client_id": self.client_id,
                      "client_secret": self.client_secret,
                      "scope": "icdapi_access",
                      "grant_type": "client_credentials"},
                verify=False, timeout=15)
            response.raise_for_status()
            self.token = response.json()["access_token"]
            print("[WHO] Token obtained successfully\n")
            return True
        except Exception as e:
            print(f"[WHO] Authentication error: {e}\n")
            return False

    def _get(self, url: str, **kwargs):
        return self.session.get(
            url, headers={"Authorization": f"Bearer {self.token}",
                          "Accept": "application/json",
                          "Accept-Language": self.LANG,
                          "API-Version": "v2"},
            verify=False, timeout=15, **kwargs)

    @staticmethod
    def _title(payload: dict) -> str:
        title = payload.get("title")
        if isinstance(title, dict):
            title = title.get("@value", "")
        return re.sub(r"</?em[^>]*>", "", title or "").strip()

    def _via_codeinfo(self, code: str) -> str:
        response = self._get(f"{self.CODEINFO_URL}/{code}")
        if response.status_code == 404:
            return ""
        response.raise_for_status()
        stem_id = (response.json() or {}).get("stemId", "")
        if not stem_id:
            return ""
        entity = self._get(stem_id)
        if entity.status_code == 404:
            return ""
        entity.raise_for_status()
        return self._title(entity.json())

    def _via_search(self, code: str) -> str:
        """Fallback: search the code as text and take the exact match."""
        response = self._get(self.SEARCH_URL,
                             params={"q": code, "useFlexisearch": "false",
                                     "flatResults": "true",
                                     "highlightingEnabled": "false",
                                     "includeKeywordResult": "false"})
        response.raise_for_status()
        for entity in (response.json().get("destinationEntities") or []):
            if (entity.get("theCode") or "").strip().upper() == code.upper():
                return self._title(entity)
        return ""

    def title(self, code: str) -> str:
        """Official title, or "" when the code could not be resolved."""
        code = (code or "").strip()
        if not code or not self.token:
            return ""
        with self._lock:
            if code in self._titles:
                return self._titles[code]

        title = ""
        try:
            title = self._via_codeinfo(code) or self._via_search(code)
        except Exception as e:
            print(f"\n    [WHO-lookup] {code}: {e}")

        with self._lock:
            self._titles[code] = title
        return title


# ─────────────────────────────────────────────────────────────────────────────
# PHASE 1 — reverse lookup
# ─────────────────────────────────────────────────────────────────────────────

def resolve_row(row: dict, who: WHOLookupClient) -> str:
    """
    Fill icd11_lookup for one row; return the outcome for the statistics.

    """
    code = (row.get("icd11_code") or "").strip()
    if not code:
        row["icd11_lookup"] = ""
        return "no_code"

    if common.is_na(code):
        # No lookup to perform: NA names no entity. The marker is echoed so
        # the column reads as a deliberate abstention rather than a title
        # that failed to resolve, which is what an empty cell would suggest.
        row["icd11_lookup"] = common.NA_CODE
        return "na"

    if title := who.title(code):
        row["icd11_lookup"] = title
        return "resolved"

    row["icd11_lookup"] = ""
    return "unresolved"



# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def _select(rows: list, column: str, overwrite: bool) -> list:
    """Rows holding a code whose `column` is still empty, unless overwriting."""
    candidates = rows if MAX_ROWS is None else rows[:MAX_ROWS]
    return [r for r in candidates
            if (r.get("icd11_code") or "").strip()
            and (overwrite or not (r.get(column) or "").strip())]


def process_csv(csv_path: str, who: WHOLookupClient, reference: dict,
                overwrite: bool) -> None:
    rows, fieldnames = common.read_csv_robust(csv_path, COLUMNS)
    if not rows:
        print(f"[CSV] {csv_path} has no data rows.\n")
        return

    pending = _select(rows, "icd11_lookup", overwrite)
    with_code = sum(1 for r in rows if (r.get("icd11_code") or "").strip())
    print(f"[CSV] {len(rows)} rows | {with_code} with icd11_code | "
          f"{len(pending)} to resolve")
    if not overwrite and with_code > len(pending):
        print(f"[CSV] {with_code - len(pending)} already had a lookup "
              f"(drop --keep to redo them)")
    print()

    stats = {"resolved": 0, "na": 0, "unresolved": 0, "no_code": 0}
    if pending:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            outcomes = list(tqdm(
                pool.map(lambda r: resolve_row(r, who), pending),
                total=len(pending), desc="Resolving codes", unit="row"))
        for outcome in outcomes:
            stats[outcome] += 1
    else:
        print("[CSV] Reverse lookup: nothing to do.\n")

    eval_stats = None
    if not SKIP_CONSISTENCY:
        print(f"\n[GT]  Evaluating against the ground truth\n")
        eval_stats = gt.evaluate(rows, reference, "11", overwrite,
                                 MAX_ROWS)

    common.write_csv(csv_path, rows, fieldnames)
    _print_stats(len(pending), stats)
    if eval_stats:
        gt.print_stats(eval_stats, "11")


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


def run_lookup(csv_paths: list[str], who: WHOLookupClient, reference: dict,
               overwrite: bool, logger: RunLogger) -> None:
    for position, csv_path in enumerate(csv_paths, 1):
        logger.run_header(position, len(csv_paths), csv_path)
        process_csv(csv_path, who, reference, overwrite)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ICD-11 reverse lookup: code -> official title, then "
                    "consistency against the ground truth.")
    parser.add_argument("--keep", action="store_true",
                        help="Leave rows that already have icd11_lookup/"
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

    who = WHOLookupClient(WHO_CLIENT_ID, WHO_CLIENT_SECRET)
    if not who.authenticate():
        return

    with RunLogger(LOG_PATH, enabled=LOGGING_ENABLED) as logger:
        logger.session_header({
            "phase": "reverse lookup + ground truth",
            "icd version": "ICD-11",
            "consistency": "(skipped)" if SKIP_CONSISTENCY else "ground truth",
            "ground truth": str(reference_path),
            "reference rows": len(reference),
            "runs": len(csv_paths),
            "rows per run": MAX_ROWS if MAX_ROWS is not None else "all",
            "workers": WORKERS,
            "overwrite": overwrite,
            "who api": WHOLookupClient.BASE_URL,
            "titles language": WHOLookupClient.LANG,
        })
        run_lookup(csv_paths, who, reference, overwrite, logger)


if __name__ == "__main__":
    main()
