"""Copy exam grades into their "(copy)" columns for a Canvas gradebook import.

Policy: of three exams, the lowest-scoring one counts half as much as the others.

Canvas setup (once):
  1. Put the three exams in their own assignment group, e.g. "Exams".
  2. Add one more assignment per exam, named exactly "<exam name> (copy)",
     with the same points possible, in the same group.
  3. Group rules: drop the 1 lowest score.
Canvas then drops one copy of each student's worst exam, so the exams weigh
2 : 2 : 1 and the lowest counts exactly half.

Each time grades change:
  1. Gradebook > Export > Export Entire Gradebook (CSV).
  2. python canvas_exam_copies.py export.csv import.csv
  3. Gradebook > Import > choose import.csv, review the changes, upload.

Blank grades stay blank. A student who misses an exam should get a 0 (or be
excused deliberately); a blank is ignored by Canvas, which changes the weights.
"""
import csv
import re
import sys

ID_COLS = ["Student", "ID", "SIS User ID", "SIS Login ID", "Section"]
NAME_ID = re.compile(r"^(.*) \((\d+)\)$")  # "Exam 1 (12345)"


def main(src, dst):
    with open(src, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    header = rows[0]

    by_name = {}
    for i, col in enumerate(header):
        m = NAME_ID.match(col)
        if m:
            by_name[m.group(1)] = i

    pairs = []  # (source index, copy index)
    for name, i in by_name.items():
        if name.endswith(" (copy)"):
            base = name[: -len(" (copy)")]
            if base not in by_name:
                sys.exit(f'No assignment named "{base}" for "{name}".')
            pairs.append((by_name[base], i))
    if not pairs:
        sys.exit('No "... (copy)" assignments found in the export.')

    id_idx = [header.index(c) for c in ID_COLS if c in header]
    out_cols = id_idx + [c for _, c in pairs]

    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([header[i] for i in out_cols])
        for row in rows[1:]:
            row = row + [""] * (len(header) - len(row))
            if row[0].strip() in ("Points Possible", "") or "Muted" in row[0]:
                w.writerow([row[i] for i in out_cols])  # keep Canvas's info rows
                continue
            for s, c in pairs:
                row[c] = row[s]
            w.writerow([row[i] for i in out_cols])

    for s, c in pairs:
        print(f"{header[s]}  ->  {header[c]}")
    print(f"Wrote {dst}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
