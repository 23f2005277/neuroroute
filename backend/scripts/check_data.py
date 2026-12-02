"""Check the question and answer files, using no API calls.

Recomputes every templated answer from the question text, and reports
mismatches, duplicates, unit problems and questions it cannot check.

    python -m scripts.check_data
    python -m scripts.check_data --remove-duplicates   # keeps .bak copies
"""
import argparse
import json
import math
import re
import shutil
from collections import defaultdict

from app.config import ROOT
from scripts.smoke import load

N = r"(-?[\d.]+)"


def _quadratic(m):
    b = float(m[2] + m[3]) if m[2] else float(m[3])
    c = float(m[4] + m[5])
    root = math.sqrt(b * b - 4 * c)
    return (-b - root) / 2, (-b + root) / 2


def _linear(m):
    a1, b1, c1 = float(m[1]), float(m[2] + m[3]), float(m[4])
    a2, b2, c2 = float(m[5]), float(m[6] + m[7]), float(m[8])
    det = a1 * b2 - a2 * b1
    return (c1 * b2 - c2 * b1) / det, (a1 * c2 - a2 * c1) / det


def _flat(f):
    return lambda m: f(*[float(x) for x in m.groups()])


def accel(v1, v2, t):
    return (v2 - v1) / 3.6 / t, (v1 + v2) / 2 / 3.6 * t


def circuit(v, r1, r2, r3):
    total = r1 + r2 * r3 / (r2 + r3)
    return total, v / total


def ap(a, d, n):
    return a + (n - 1) * d, n / 2 * (2 * a + (n - 1) * d)


# name: (pattern, function returning the expected values in answer order)
TEMPLATES = {
    "accel": (r"from " + N + r" km/h to " + N + r" km/h in " + N + r" s", _flat(accel)),
    "braking": (r"A " + N + r" kg vehicle travelling at " + N + r" km/h comes to rest uniformly over "
                + N + r" m", _flat(lambda m, v, d: (0.5 * m * (v / 3.6) ** 2 / d / 1000,))),
    "density": (r"mass of " + N + r" g and a volume of " + N + r" cm\^3",
                _flat(lambda m, v: (m / 1000 / (v * 1e-6),))),
    "projectile": (r"ground at " + N + r" m/s\. Its launch angle has sine " + N + r" and cosine " + N
                   + r"\. Take g = " + N, _flat(lambda v, s, c, g: (2 * v * s / g, v * c * 2 * v * s / g))),
    "circuit": (r"ideal " + N + r" V battery is connected to a " + N + r" ohm resistor in series with a "
                r"parallel combination of " + N + r" ohm and " + N + r" ohm", _flat(circuit)),
    "heating": (r"A " + N + r" kg sample with specific heat capacity " + N + r" J/\(kg K\) is heated through "
                + N + r" K by a constant " + N + r" W heater",
                _flat(lambda m, c, dt, p: (m * c * dt, m * c * dt / p))),
    "quadratic": (r"Solve x\^2 (([+-]) )?" + N.replace("-?", "") + r"x ([+-]) " + N.replace("-?", "")
                  + r" = 0", None),
    "linear": (r"equations " + N.replace("-?", "") + r"x ([+-]) " + N.replace("-?", "") + r"y = " + N
               + r" and " + N.replace("-?", "") + r"x ([+-]) " + N.replace("-?", "") + r"y = " + N, _linear),
    "probability": (r"contains " + N + r" red balls and " + N + r" balls of other colours",
                    _flat(lambda r, o: (r / (r + o) * (r - 1) / (r + o - 1),))),
    "progression": (r"first term " + N + r", common difference " + N + r", and " + N + r" terms",
                    _flat(ap)),
}


def quadratic(question):
    m = re.search(r"Solve x\^2 ([+-]) ([\d.]+)x ([+-]) ([\d.]+) = 0", question)
    if not m:
        return None, None
    b, c = float(m[1] + m[2]), float(m[3] + m[4])
    root = math.sqrt(b * b - 4 * c)
    return (m[1], m[2], m[3], m[4]), ((-b - root) / 2, (-b + root) / 2)


def expected(question):
    """Return (template, numbers, values), or None if no template matches."""
    for name, (pattern, function) in TEMPLATES.items():
        if name == "quadratic":
            numbers, values = quadratic(question)
            if values:
                return name, numbers, values
            continue
        m = re.search(pattern, question)
        if m:
            return name, m.groups(), tuple(function(m))
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remove-duplicates", action="store_true")
    args = parser.parse_args()

    questions, answers = load("questions.jsonl"), load("answers.jsonl")
    problems = []
    if [q["id"] for q in questions] != [a["id"] for a in answers]:
        problems.append("question ids and answer ids differ in number or order")
    ids = [q["id"] for q in questions]
    if len(set(ids)) != len(ids):
        problems.append("some ids appear twice")

    keys = {a["id"]: a for a in answers}
    seen, drop, unchecked, checked = {}, set(), [], 0
    by_split = defaultdict(int)
    for q in questions:
        by_split[q.get("split", "?")] += 1
        k = keys.get(q["id"])
        if k is None:
            problems.append(f"{q['id']}: no answer")
            continue
        fields = [(f["name"], f["unit"]) for f in q["answer_fields"]]
        if fields != [(a["name"], a["unit"]) for a in k["answers"]]:
            problems.append(f"{q['id']}: answer names or units differ from the question")
        found = expected(q["question"])
        if not found:
            unchecked.append(q["id"])
            continue
        template, numbers, values = found
        checked += 1
        given = [a["value"] for a in k["answers"]]
        # A question may ask for only the first quantity of its template.
        if len(given) > len(values) or not all(
                math.isclose(g, v, rel_tol=2e-4, abs_tol=1e-6) for g, v in zip(given, values)):
            problems.append(f"{q['id']}: key says {given}, recomputed {[round(v, 6) for v in values]}")
        signature = (template, numbers)
        if signature in seen:
            drop.add(q["id"])
            print(f"{q['id']} repeats {seen[signature]} (same numbers; only wording differs)")
        else:
            seen[signature] = q["id"]

    print(f"\n{len(questions)} questions {dict(by_split)}")
    print(f"Answers recomputed from the question text: {checked}")
    print(f"Not checkable by template (check by hand): {unchecked or 'none'}")
    print(f"Repeated questions: {sorted(drop) or 'none'}")
    for p in problems:
        print("PROBLEM:", p)
    print("Answer errors found:", len([p for p in problems if "recomputed" in p]))

    if args.remove_duplicates and drop:
        for name, rows in (("questions.jsonl", questions), ("answers.jsonl", answers)):
            path = ROOT / "data" / name
            shutil.copy(path, str(path) + ".bak")
            path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                    for r in rows if r["id"] not in drop), encoding="utf-8")
        print(f"Removed {len(drop)} repeated questions. Backups saved as .bak files.")


if __name__ == "__main__":
    main()
