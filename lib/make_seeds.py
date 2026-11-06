"""
make_seeds.py — generate the input-only run1..10.csv for cascade-match.

Takes a reference CSV holding the four input columns and writes N identical
copies into each target folder, with every result column blank. This is the
state icd-experiment.py expects: it reads diagnosis_en and fills the rest.

Usage:
    python make_seeds.py <reference.csv> <target_dir> [n_runs]
"""
import csv
import sys
from pathlib import Path

INPUT_COLUMNS = ["filename", "diagnosis_es", "diagnosis_en", "clinical_summary"]


def main() -> None:
    reference, target = Path(sys.argv[1]), Path(sys.argv[2])
    n_runs = int(sys.argv[3]) if len(sys.argv) > 3 else 10

    with open(reference, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = list(rows[0])

    blank = [{c: (row.get(c, "") if c in INPUT_COLUMNS else "")
              for c in fieldnames} for row in rows]

    target.mkdir(parents=True, exist_ok=True)
    for i in range(1, n_runs + 1):
        with open(target / f"run{i}.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\r\n")
            writer.writeheader()
            writer.writerows(blank)

    print(f"{n_runs} seeds x {len(blank)} rows -> {target}")


if __name__ == "__main__":
    main()
