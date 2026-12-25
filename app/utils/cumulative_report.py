"""
Cumulative report: one student's last 2-9 big tests, side by side.

Built only from the student's `student_quiz_reports_v2` docs (one per test), so
no extra data source is needed. `build_cumulative_report(items)` picks the tests
and returns everything the template prints, including the plain-English
comments; it returns None when the student has fewer than MIN_TESTS big tests.

`build_cohort_student_report` makes the same report for a batch PDF, where the
LMS picks the tests (see utils/cumulative_batch.py): a test the student missed
is shown as "Absent" instead of being replaced by an older one.

Wording rules follow the approved "AIAT student report" spec (JEE and NEET).
Ranks from that spec are not shown yet.
"""

import re
from datetime import date

from markupsafe import Markup

BIG_TEST_FORMATS = {
    "major_test",
    "full_syllabus_test",
    "mock_test",
    "part_test",
    "previous_year_test",
}
# The report is written for JEE and NEET only (its wording, marking line and chapter
# priorities). Tests in any other stream (CLAT, CA, CET/NDA, CUET...) are never picked:
# they would be labelled "JEE Main", mix unrelated papers, or, when taken last, replace
# a JEE/NEET student's own tests. A student with only such tests gets no report.
REPORT_STREAMS = {"engineering", "medical"}
MAX_TESTS = 9
MIN_TESTS = 2
# Part 2 (right/wrong/skipped rows) shows at most this many tests, the last ones
# written: its comments compare only the last two, and 9 rows per subject don't
# fit page 1. Part 1's marks charts show every test.
PART2_TESTS = 3
# Page-1 print zoom. NEET prints at 0.83 throughout (4 subjects' rows); with more
# than PART2_TESTS tests the marks charts take two rows, so page 1 shrinks a bit more.
PAGE_ZOOM = {"jee": 1, "neet": 0.83}
MANY_TESTS_P1_ZOOM = {"jee": 0.84, "neet": 0.76}
SUBJECT_ORDER = ["Physics", "Chemistry", "Maths", "Mathematics", "Biology"]
COUNT_FIELDS = ("num_correct", "num_wrong", "num_partially_correct", "num_skipped")

# "AIET-01-G12-PCM", "JNV-G12-MT-02-...", "G12-Baseline Test" -> 12
_GRADE_IN_NAME = re.compile(r"(?:^|[^A-Za-z0-9])G(9|1[0-2])(?!\d)")
# Old question system names chapters "12C20 - Electrochemistry"; the new one
# says "Electrochemistry". Dropping the code lets same-named chapters merge and
# take the current priority. Never match on the code itself: it was renumbered.
_OLD_CHAPTER_CODE = re.compile(r"^\s*\d+[A-Z]+\d+\s*-\s*")
# "JNV-G12-MT-02-JEE Main (AIAT-02)" -> "AIAT-02"
_SHORT_NAME = re.compile(r"\b(AI[AE]T)[-\s]?(\d+)\b", re.IGNORECASE)


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _fmt(value: float) -> str:
    """Marks as printed: 49, 49.5, -3."""
    value = round(value, 1)
    return str(int(value)) if value == int(value) else str(value)


def _plural(count, word: str, plural: str = None) -> str:
    return f"{_fmt(count)} {word if count == 1 else (plural or word + 's')}"


def _counts(row: dict) -> dict:
    """Right/wrong/skipped of a subject or chapter row. Partially-correct
    answers count as right here (only JEE Advanced has them, and those papers
    are not picked)."""
    right = int(_num(row.get("num_correct")) + _num(row.get("num_partially_correct")))
    wrong = int(_num(row.get("num_wrong")))
    skipped = int(_num(row.get("num_skipped")))
    # `total_questions` on v2 subject rows is the whole paper's count, so sum instead.
    return {"r": right, "w": wrong, "s": skipped, "n": right + wrong + skipped}


def _grade_from_name(name: str):
    match = _GRADE_IN_NAME.search(name or "")
    return match.group(1) if match else None


def select_tests(items: list) -> list:
    """The student's last MAX_TESTS big tests, oldest first.

    Big = major/full-syllabus/mock/part test or previous-year paper, in a
    JEE or NEET stream, submitted, not a Baseline or a JEE Advanced paper, written for the
    student's grade (when the name says), and in the stream of the student's
    latest big test. A test name taken twice
    keeps only the later sitting.
    """
    candidates = []
    for item in items:
        header = item.get("report_header") or {}
        overall = item.get("overall_performance") or {}
        name = header.get("test_name") or ""
        lname = name.lower()
        if header.get("test_format") not in BIG_TEST_FORMATS:
            continue
        if header.get("stream") not in REPORT_STREAMS:
            continue
        if "baseline" in lname or "advance" in lname:
            continue
        if overall.get("has_quiz_ended") is False or not header.get("test_date"):
            continue
        if not item.get("subject_performance"):
            continue
        name_grade = _grade_from_name(name)
        student_grade = str(header.get("grade") or "").strip()
        if name_grade and student_grade and name_grade != student_grade:
            continue
        candidates.append(item)

    if not candidates:
        return []
    candidates.sort(key=lambda i: str(i["report_header"]["test_date"]))
    stream = candidates[-1]["report_header"].get("stream")

    by_name = {}
    for item in candidates:
        if item["report_header"].get("stream") == stream:
            by_name[item["report_header"]["test_name"]] = item  # later wins
    picked = sorted(
        by_name.values(), key=lambda i: str(i["report_header"]["test_date"])
    )
    return picked[-MAX_TESTS:]


def _subject_order(names) -> list:
    rank = {s: i for i, s in enumerate(SUBJECT_ORDER)}
    return sorted(names, key=lambda s: (rank.get(s, len(rank)), s))


def _short_test_name(name: str) -> str:
    match = _SHORT_NAME.search(name or "")
    if match:
        return f"{match.group(1).upper()}-{match.group(2)}"
    return name


def _parse_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _month_span(dates) -> str:
    dates = [d for d in dates if d]
    if not dates:
        return ""
    first, last = dates[0], dates[-1]
    if first.year != last.year:
        return f"{first:%b %Y}–{last:%b %Y}"
    if first.month == last.month:
        return f"{last:%b %Y}"
    return f"{first:%b}–{last:%b %Y}"


def _change(prev, last):
    """Change line under a marks chart: (css class, text)."""
    if prev is None or last is None:
        return "", "—"
    diff = round(last - prev, 1)
    if diff > 0:
        return "up", f"▲ {_plural(diff, 'mark')} more"
    if diff < 0:
        return "down", f"▼ {_plural(-diff, 'mark')} less"
    return "", "same"


def _chart(name, out_of, marks, labels, written, is_total=False) -> dict:
    """One marks chart. `written` holds the positions of the tests the student
    wrote; the change line compares the last two of those."""
    last = written[-1]
    prev = written[-2] if len(written) > 1 else None
    cols = []
    for i, (label, value) in enumerate(zip(labels, marks)):
        pct = (
            0
            if value is None or out_of <= 0
            else max(0, min(100, value / out_of * 100))
        )
        cols.append(
            {
                "label": label,
                "num": i + 1,
                "marks": None if value is None else _fmt(value),
                "pct": round(pct, 1),
                "last": i == last,
                "absent": i not in written,
            }
        )
    cls, text = _change(None if prev is None else marks[prev], marks[last])
    return {
        "name": name,
        "out_of": _fmt(out_of),
        "cols": cols,
        "total": is_total,
        "change_from": (
            labels[last] if prev is None else f"{labels[prev]} → {labels[last]}"
        ),
        "change_cls": cls,
        "change_text": text,
    }


def _paper_line(subjects: list) -> str:
    """'Each subject has 25 questions and 100 marks, so the full paper is 300 marks.'"""
    total = sum(s["max"] for s in subjects)
    shapes = {(s["n"], s["max"]) for s in subjects}
    if len(shapes) == 1:
        n, mx = shapes.pop()
        return (
            f"Each subject has {n} questions and {_fmt(mx)} marks, "
            f"so the full paper is {_fmt(total)} marks."
        )
    parts = [
        f"{s['name']} has {s['n']} questions ({_fmt(s['max'])} marks)" for s in subjects
    ]
    return f"{'. '.join(parts)}. The full paper is {_fmt(total)} marks."


def _subject_comment(subj, last, prev, L, P, is_neet) -> str:
    """One plain sentence (or two) under a subject in Part 2, about the latest test."""
    r, w, s, n = last["r"], last["w"], last["s"], last["n"]
    tried = r + w
    x = None if prev is None else prev["marks"]
    y = last["marks"]

    if tried == 0:
        return (
            f"In {L} you did not answer any question. Every skipped question is 0 marks. "
            "Try the questions you know."
        )

    many_skipped = s >= (0.4 * n if is_neet else 0.6 * n)
    if many_skipped:
        lead = ""
        if tried >= 3 and r >= 2 * w:
            lead = f"When you answer, you are often right: {r} of {tried} in {L}. "
        if is_neet and prev is not None and prev["s"] - s >= 5:
            return lead + (
                f"You skipped fewer questions than in {P} ({prev['s']} → {s}), which is good. "
                f"But {s} of {n} is still a lot. Try more questions."
            )
        start = f"But in {L}" if lead else f"In {L}"
        before = f" ({P}: {prev['s']})" if prev is not None else ""
        return lead + (
            f"{start} you skipped {s} of {n} questions{before}. "
            "Every skipped question is 0 marks. Try more questions."
        )

    if w > r:
        return (
            f"In {L} you had {w} wrong and {r} right. Each wrong answer takes away 1 mark. "
            "Answer only when you are sure."
        )

    if x is not None and y > x:
        if not is_neet:
            return f"Your marks went up: {_fmt(x)} → {_fmt(y)}. Keep going."
        if w < prev["w"]:
            return (
                f"Very good. Wrong answers went down from {prev['w']} to {w}, "
                f"and your marks went up from {_fmt(x)} to {_fmt(y)}."
            )
        return f"Your marks went up from {_fmt(x)} to {_fmt(y)}. Keep going."

    if x is not None and x - y >= 0.05 * subj["max"]:
        text = f"Your marks went down from {_fmt(x)} to {_fmt(y)}."
        if not is_neet:
            return (
                text + f" In {L} you had {_plural(w, 'wrong answer')} and skipped {s}."
            )
        if r < prev["r"]:
            text += f" Right answers went down from {prev['r']} to {r}."
        if w > prev["w"]:
            text += f" Wrong answers went up from {prev['w']} to {w}."
        if s > prev["s"]:
            text += f" Skipped questions went up from {prev['s']} to {s}."
        return text

    return f"In {L} you got {r} right, {w} wrong and skipped {s}."


def _chapter_tables(tests, subjects, show_all) -> list:
    """Chapter counts added together across the picked tests, one table per subject."""
    chapters = {}
    for item in tests:  # oldest first, so a later test's priority wins
        for ch in item.get("chapter_performance") or []:
            name = _OLD_CHAPTER_CODE.sub("", ch.get("chapter_name") or "").strip()
            key = (ch.get("subject"), name)
            if not key[0] or not key[1]:
                continue
            row = chapters.setdefault(
                key, {"name": key[1], "priority": None, "q": 0, "r": 0, "w": 0, "s": 0}
            )
            c = _counts(ch)
            row["q"] += c["n"]
            row["r"] += c["r"]
            row["w"] += c["w"]
            row["s"] += c["s"]
            if ch.get("priority"):
                row["priority"] = ch["priority"]

    order = {"High": 0, "Medium": 1, "Low": 2}
    tables = []
    for subj in subjects:
        rows = [
            row
            for (sname, _), row in chapters.items()
            if sname == subj["name"] and row["q"] > 0
        ]
        if not show_all:
            rows = [row for row in rows if row["priority"] == "High"]
        rows.sort(key=lambda c: (order.get(c["priority"], 3), -c["q"], c["name"]))
        total = {k: sum(row[k] for row in rows) for k in ("q", "r", "w", "s")}
        tables.append({"subject": subj["name"], "rows": rows, "total": total})
    return tables


def _chapter_detail(ch) -> str:
    parts = []
    if ch["s"]:
        parts.append(
            f"all {ch['s']} skipped"
            if ch["s"] == ch["q"]
            else f"{ch['s']} of {ch['q']} skipped"
        )
    if ch["w"]:
        parts.append(
            f"all {ch['w']} wrong" if ch["w"] == ch["q"] else f"{ch['w']} wrong"
        )
    return ", ".join(parts)


def _todo_item(table, fallback) -> Markup:
    """One 'What to do next' line for a subject."""
    name = table["subject"]
    totals = table["total"] if table["rows"] else fallback
    q, r, w, s = totals["q"], totals["r"], totals["w"], totals["s"]

    if q and w == 0 and s == 0:
        return Markup("<b>{}: very good.</b> You got all {} questions right.").format(
            name, q
        )
    if s >= q / 2:
        title, verb = "try more questions.", "Start with"
    elif w > r:
        title, verb = "check your answers.", "Start with"
    elif r >= 0.6 * q:
        title, verb = "good work, keep going.", "Revise"
    else:
        title, verb = "practise these chapters.", "Start with"

    weak = sorted(
        (c for c in table["rows"] if c["w"] + c["s"] > 0),
        key=lambda c: (c["priority"] != "High", -(c["w"] + c["s"]), -c["q"], c["name"]),
    )[:2]
    text = Markup("<b>{}: {}</b>").format(name, title)
    if weak:
        named = [
            Markup("<b>{}</b> ({})").format(c["name"], _chapter_detail(c)) for c in weak
        ]
        text += Markup(" {} {}.").format(verb, Markup(" and ").join(named))
    return text


def has_cumulative_report(items: list) -> bool:
    """Whether build_cumulative_report would produce a report for these docs.

    Same test pick, so a client that hides its cumulative-report button on
    False never sends a student to the "not yet" page, and never hides it from
    one who has a report.
    """
    return len(select_tests(items)) >= MIN_TESTS


def build_cumulative_report(items: list, today: date = None):
    tests = select_tests(items)
    if len(tests) < MIN_TESTS:
        return None

    header = tests[-1].get("report_header") or {}
    is_neet = header.get("stream") == "medical"
    grade = str(header.get("grade") or "").strip()
    columns = [
        {
            "name": _short_test_name(t["report_header"].get("test_name", "")),
            "date": t["report_header"].get("test_date"),
            "doc": t,
        }
        for t in tests
    ]
    # Grade 11 JEE has few High chapters early on, so list all.
    show_all = not is_neet and grade == "11"
    return _build_report(columns, is_neet, grade, show_all, today)


def build_cohort_student_report(
    tests: list,
    docs: list,
    *,
    is_neet: bool,
    grade,
    show_all_chapters: bool,
    school: str = None,
    mentor_name: str = None,
    today: date = None,
):
    """One student's report over the tests picked for the whole cohort.

    tests: [{"label", "date"}], oldest first. docs: the student's v2 doc for each
    of them, None where they were absent. Returns None if they wrote none.
    """
    if not any(docs):
        return None
    columns = [
        {"name": t["label"], "date": t["date"], "doc": doc}
        for t, doc in zip(tests, docs)
    ]
    report = _build_report(columns, is_neet, str(grade), show_all_chapters, today)
    report["mentor_name"] = mentor_name
    if school:
        report["school"] = school
    return report


def _build_report(columns, is_neet, grade, show_all, today) -> dict:
    """Everything the template prints. columns: [{"name", "date", "doc"}], oldest
    first; doc is None for a test the student was absent for (at least one isn't)."""
    labels = [f"Test {i + 1}" for i in range(len(columns))]
    written = [i for i, c in enumerate(columns) if c["doc"]]
    last_i = written[-1]
    prev_i = written[-2] if len(written) > 1 else None
    L = labels[last_i]
    P = None if prev_i is None else labels[prev_i]
    tests = [columns[i]["doc"] for i in written]
    latest = tests[-1]
    header = latest.get("report_header") or {}
    exam = "NEET" if is_neet else "JEE Main"
    exam_key = "neet" if is_neet else "jee"

    # Per test: subject name -> counts + marks. Empty for an absent test.
    per_test = []
    for item in (c["doc"] or {} for c in columns):
        subjects = {}
        for row in item.get("subject_performance") or []:
            c = _counts(row)
            c["marks"] = _num(row.get("marks_scored"))
            c["max"] = _num(row.get("max_marks_possible"))
            subjects[row.get("subject")] = c
        per_test.append(subjects)

    subjects = []
    for name in _subject_order(per_test[last_i].keys()):
        last = per_test[last_i][name]
        subjects.append({"name": name, "n": last["n"], "max": last["max"]})

    # Part 1: marks charts
    totals = [
        (
            _num((c["doc"].get("overall_performance") or {}).get("marks_scored"))
            if c["doc"]
            else None
        )
        for c in columns
    ]
    out_of = _num((latest.get("overall_performance") or {}).get("max_marks_possible"))
    out_of = out_of or sum(s["max"] for s in subjects)
    charts = [_chart("Total", out_of, totals, labels, written, is_total=True)]
    for subj in subjects:
        marks = [
            t[subj["name"]]["marks"] if subj["name"] in t else None for t in per_test
        ]
        charts.append(_chart(subj["name"], subj["max"], marks, labels, written))

    # Part 2: right / wrong / skipped per test, plus one comment per subject.
    # Many tests: only the last PART2_TESTS written (absent ones are in Part 1).
    many = len(columns) > PART2_TESTS
    part2_tests = written[-PART2_TESTS:] if many else list(range(len(columns)))
    widest = max(s["n"] for s in subjects) or 1
    use_boxes = widest <= 30
    part2 = []
    for subj in subjects:
        rows = []
        for i in part2_tests:
            label, t = labels[i], per_test[i]
            c = t.get(subj["name"])
            if c is None:
                rows.append(
                    {"label": label, "missing": True, "absent": i not in written}
                )
                continue
            n = c["n"] or 1
            rows.append(
                {
                    "label": label,
                    "r": c["r"],
                    "w": c["w"],
                    "s": c["s"],
                    "n": c["n"],
                    "tried": c["r"] + c["w"],
                    "boxes": "r" * c["r"] + "w" * c["w"] + "s" * c["s"],
                    "width": round(c["n"] / widest * 100, 1),
                    "pr": round(c["r"] / n * 100, 1),
                    "pw": round(c["w"] / n * 100, 1),
                    "ps": round(c["s"] / n * 100, 1),
                }
            )
        prev = None if prev_i is None else per_test[prev_i].get(subj["name"])
        comment = _subject_comment(
            subj, per_test[last_i][subj["name"]], prev, L, P, is_neet
        )
        part2.append({"name": subj["name"], "rows": rows, "comment": comment})

    # Part 3: chapters
    tables = _chapter_tables(tests, subjects, show_all)
    fallback = {}
    for subj in subjects:
        f = {"q": 0, "r": 0, "w": 0, "s": 0}
        for t in per_test:
            c = t.get(subj["name"])
            if c:
                f["q"] += c["n"]
                f["r"] += c["r"]
                f["w"] += c["w"]
                f["s"] += c["s"]
        fallback[subj["name"]] = f

    def right_share(table):
        tot = table["total"] if table["rows"] else fallback[table["subject"]]
        return tot["r"] / tot["q"] if tot["q"] else 1

    todo = [
        _todo_item(t, fallback[t["subject"]]) for t in sorted(tables, key=right_share)
    ]

    dates = [_parse_date(c["date"]) for c in columns]
    test_list = []
    for label, column, d in zip(labels, columns, dates):
        test_list.append(
            {
                "label": label,
                "name": column["name"],
                "date": f"{d.day} {d:%b}" if d else "",
            }
        )

    today = today or date.today()
    return {
        "student_name": header.get("student_name") or "",
        "student_id": latest.get("student_id") or header.get("student_id") or "",
        "school": latest.get("school") or "",
        "grade": grade,
        "exam": exam,
        "is_neet": is_neet,
        "num_tests": len(columns),
        "num_written": len(written),
        "many_tests": many,
        "part2_count": len(part2_tests),
        "zoom_p1": (MANY_TESTS_P1_ZOOM if many else PAGE_ZOOM)[exam_key],
        "zoom_p2": PAGE_ZOOM[exam_key],
        "absent_labels": [x for i, x in enumerate(labels) if i not in written],
        "months": _month_span(dates),
        "tests": test_list,
        "paper_line": _paper_line(subjects),
        "charts": charts,
        "use_boxes": use_boxes,
        "part2": part2,
        "show_all_chapters": show_all,
        "chapter_tables": tables,
        "todo": todo,
        "as_of": f"{today.day} {today:%b %Y}",
    }
