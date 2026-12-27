"""Curve exams, half-weight each student's lowest exam and lowest lab report,
and write the results as a Canvas gradebook import CSV.

Exams (any points possible):
  1. percent  = raw / points possible
  2. curved   = percent * 50 * (40 / median percent*50)   -> median student gets 40/50
               (capped at 50 unless --no-cap)
  3. weight   = 0.5 for the student's lowest curved exam, 1 for the other two
  4. weighted = curved * weight;  Exam total = sum (out of 125)

Lab reports (no curve):
  weight 0.5 on the student's lowest lab by percent, 1 on the others;
  weighted = raw points * weight;  Lab total = sum.

Usage:
  python canvas_weighted_totals.py export.csv out.csv \
      --exams "Exam 1" "Exam 2" "Exam 3" \
      --labs "Lab Report 1" "Lab Report 2" "Lab Report 3"

Names match the start of the Canvas column ("Exam 1" matches "Exam 1 (12345)").
Blank or excused grades count as 0; the script lists them so you can check.
The medians are taken over students with a grade for that exam.
Import out.csv in Canvas (Gradebook > Import): each new column becomes a new
assignment. Set those to "do not count toward final grade" if you only want
the totals counted, or put the totals in their own weighted group.
"""
import argparse
import csv
import re
import statistics
import sys

ID_COLS = ["Student", "ID", "SIS User ID", "SIS Login ID", "Integration ID", "Section"]
NAME_ID = re.compile(r"^(.*) \((\d+)\)$")


def find_col(header, name):
    hits = [i for i, c in enumerate(header)
            if (m := NAME_ID.match(c)) and m.group(1) == name]
    if len(hits) != 1:
        sys.exit(f'Expected one column named "{name}", found {len(hits)}.')
    return hits[0]


def num(s):
    try:
        return float(s)
    except ValueError:
        return None


def lowest_half(values):
    """Weights 1, with 0.5 on the first lowest value."""
    lo = min(range(len(values)), key=lambda k: values[k])
    return [0.5 if k == lo else 1.0 for k in range(len(values))]


def r(x):
    return f"{x:.2f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("out")
    ap.add_argument("--exams", nargs=3, required=True)
    ap.add_argument("--labs", nargs=3, required=True)
    ap.add_argument("--exam-points", nargs=3, type=float,
                    help="points each exam was graded out of, if Canvas's points possible is wrong")
    ap.add_argument("--scale", type=float, default=50, help="exam points after curve")
    ap.add_argument("--median", type=float, default=40, help="target median")
    ap.add_argument("--no-cap", action="store_true", help="allow curved exams above --scale")
    a = ap.parse_args()

    with open(a.export, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    pp_row = next((r_ for r_ in rows[1:] if r_ and r_[0].strip() == "Points Possible"), None)
    if pp_row is None:
        sys.exit("No Points Possible row in the export.")
    students = [r_ for r_ in rows[1:] if r_ and r_[0].strip()
                and r_[0].strip() not in ("Points Possible", "Test Student", "Student, Test")
                and "Muted" not in r_[0]]

    exam_i = [find_col(header, n) for n in a.exams]
    lab_i = [find_col(header, n) for n in a.labs]
    pts = {i: num(pp_row[i]) for i in exam_i + lab_i}
    for i, p in pts.items():
        if not p:
            sys.exit(f"No points possible for {header[i]}.")
    if a.exam_points:
        pts.update(zip(exam_i, a.exam_points))

    missing = []
    excused = []

    def score(row, i):
        v = num(row[i]) if i < len(row) else None
        if v is None:
            missing.append(f"{row[0]}: {header[i]}")
            return 0.0
        return v

    # Exam curve factors: median of percent*scale over graded students -> target.
    factors = []
    for i in exam_i:
        graded = [num(s[i]) / pts[i] * a.scale for s in students if num(s[i]) is not None]
        med = statistics.median(graded)
        factors.append(a.median / med)
        print(f"{header[i]}: median {med:.2f}/{a.scale:g} -> x{a.median / med:.3f}")

    out_head = [c for c in ID_COLS if c in header]
    id_idx = [header.index(c) for c in out_head]
    out_head += ([f"{n} curved" for n in a.exams] + [f"{n} weighted" for n in a.exams]
                 + ["Exam total"]
                 + [f"{n} weighted" for n in a.labs] + ["Lab total"])
    # Reuse the Canvas ID of a column imported earlier, so re-importing updates it.
    existing = {m.group(1): c for c in header if (m := NAME_ID.match(c))}
    out_head = [existing.get(c, c) for c in out_head]
    lab_pts = [pts[i] for i in lab_i]
    pp_out = (["Points Possible"] + [""] * (len(id_idx) - 1)
              + [r(a.scale)] * 6 + [r(2.5 * a.scale)]
              + [r(p) for p in lab_pts] + [r(sum(lab_pts) - 0.5 * min(lab_pts))])

    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(out_head)
        w.writerow(pp_out)
        for s in students:
            curved = []
            for i, k in zip(exam_i, factors):
                c = score(s, i) / pts[i] * a.scale * k
                curved.append(c if a.no_cap else min(c, a.scale))
            took_all = all(num(s[i]) is not None for i in exam_i)
            wts = lowest_half(curved) if took_all else [1.0] * len(curved)
            ew = [c * wt for c, wt in zip(curved, wts)]  # no half weight unless all 3 taken

            if all(s[i].strip().upper() == "EX" for i in lab_i):
                lab_cells = [""] * 4  # excused from every lab: no lab total
                excused.append(s[0])
            else:
                raw = [score(s, i) for i in lab_i]
                lw = lowest_half([v / p for v, p in zip(raw, lab_pts)])
                lv = [v * wt for v, wt in zip(raw, lw)]
                lab_cells = [r(x) for x in lv] + [r(sum(lv))]

            w.writerow([s[i] for i in id_idx]
                       + [r(c) for c in curved] + [r(x) for x in ew] + [r(sum(ew))]
                       + lab_cells)

    if excused:
        print(f"\nExcused from every lab, lab total left blank: {', '.join(excused)}")
    if missing:
        print(f"\n{len(missing)} blank/excused grades counted as 0:")
        for m in missing:
            print("  " + m)
    print(f"\nWrote {a.out} ({len(students)} students)")


if __name__ == "__main__":
    main()
