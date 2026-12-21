"""
Cumulative-report batch: one PDF with every student's cumulative report over the
tests af_lms picked for the cohort, 2 pages per student.

The report itself is the one Gurukul links to (utils/cumulative_report.py, same
template). This module finds each roster student's doc per test, renders, makes
each page fit its sheet, and merges.
"""

import io
from collections import Counter

from pypdf import PdfReader, PdfWriter

from utils.combined_report import _env, append_report, html_to_pdf_bytes
from utils.cumulative_report import build_cohort_student_report

TEMPLATE_NAME = "student_cumulative_report.html"
PAGES_PER_STUDENT = 2
# On page 2 and nowhere before it: how we tell which page spilled over.
PAGE_2_HEADING = "What to do next"
ZOOM_STEP = 0.03
MIN_ZOOM = 0.55
ID_FIELDS = ("user_id", "student_id", "apaar_id")
# Names come from people and the LMS, so escape them.
_escaping_env = _env.overlay(autoescape=True)
BLANK_IDS = {"", "nan", "none", "null"}


def _ids(record: dict) -> list:
    """(field, id) pairs, the most reliable id first. Blanks are skipped: stored
    docs hold "" or "nan" for a missing apaar_id, which would match strangers."""
    pairs = [(f, str(record.get(f) or "").strip()) for f in ID_FIELDS]
    return [(f, v) for f, v in pairs if v.lower() not in BLANK_IDS]


def roster_docs(docs, students: list) -> list:
    """The docs of roster students. docs can be a generator: a session can span
    many schools, so the rest are dropped as they are read."""
    wanted = {key for student in students for key in _ids(student)}
    return [doc for doc in docs if not wanted.isdisjoint(_ids(doc))]


def _docs_by_id(docs: list) -> dict:
    """(field, id) -> (position, doc) of the student's latest submitted doc for
    one test; a higher position is a later sitting."""
    submitted = [
        d
        for d in docs
        if d.get("subject_performance")
        and (d.get("overall_performance") or {}).get("has_quiz_ended") is not False
    ]
    submitted.sort(key=lambda d: str((d.get("report_header") or {}).get("test_date")))
    by_id = {}
    for position, doc in enumerate(submitted):
        for key in _ids(doc):
            by_id[key] = (position, doc)
    return by_id


def _latest_doc(by_id: dict, ids: list):
    """The student's last sitting, whichever of their ids it carries: the one
    Gurukul's report keeps too (select_tests)."""
    found = [by_id[key] for key in ids if key in by_id]
    return max(found, key=lambda match: match[0])[1] if found else None


def build_student_reports(job: dict, docs_per_test: list) -> list:
    """The report of every roster student who wrote at least one of the tests,
    by name then student ID. docs_per_test: each test's v2 docs, in job order."""
    indexes = [_docs_by_id(docs) for docs in docs_per_test]
    reports = []
    for student in job["students"]:
        ids = _ids(student)
        docs = [_latest_doc(by_id, ids) for by_id in indexes]
        report = build_cohort_student_report(
            job["tests"],
            docs,
            is_neet=job["design"] == "neet",
            grade=job["grade"],
            show_all_chapters=job["chapter_scope"] == "all_with_priority",
            school=job.get("school_name"),
            mentor_name=student.get("mentor_name"),
        )
        if report:
            reports.append(report)

    def name_key(report):
        return " ".join(report["student_name"].lower().split())

    names = Counter(name_key(r) for r in reports)
    for report in reports:
        report["show_student_id"] = bool(
            names[name_key(report)] > 1 and report["student_id"]
        )
    return sorted(reports, key=lambda r: (name_key(r), str(r["student_id"])))


def _render(report: dict, fit: dict) -> PdfReader:
    html = _escaping_env.get_template(TEMPLATE_NAME).render(r=report, pdf=True, fit=fit)
    return PdfReader(io.BytesIO(html_to_pdf_bytes(html)))


def _page_that_spilled(reader: PdfReader):
    """ "p1" or "p2", or None when the report is 2 pages."""
    if len(reader.pages) <= PAGES_PER_STUDENT:
        return None
    return "p2" if PAGE_2_HEADING in reader.pages[1].extract_text() else "p1"


def _render_on_two_pages(report: dict) -> PdfReader:
    """Shrink whichever page doesn't fit until the report is 2 pages. Every
    student starts at full size, so one long report doesn't shrink the rest."""
    fit = {"p1": None, "p2": None}  # zoom per page; None = the template's own
    while True:
        reader = _render(report, fit)
        page = _page_that_spilled(reader)
        if page is None or fit[page] and fit[page] <= MIN_ZOOM:
            return reader
        full_size = report["zoom_p1"] if page == "p1" else report["zoom_p2"]
        fit[page] = round((fit[page] or full_size) - ZOOM_STEP, 2)


def build_cumulative_pdf(reports: list) -> bytes:
    """Render every report and merge them, each starting on a fresh sheet."""
    writer = PdfWriter()
    too_long = 0
    for report in reports:
        reader = _render_on_two_pages(report)
        too_long += len(reader.pages) > PAGES_PER_STUDENT
        append_report(writer, reader)

    print(
        f"[cumulative] {len(reports)} students, {len(writer.pages)} pages, "
        f"{too_long} over {PAGES_PER_STUDENT} pages"
    )
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def pdf_filename(job: dict, student_count: int) -> str:
    """ "<School> G12 NEET - Cumulative AIAT-04 to Mock Test-01 (17 students).pdf"."""
    tests = job["tests"]
    return (
        f"{job.get('school_name') or job['school_code']} G{job['grade']} "
        f"{job['design'].upper()} - Cumulative {tests[0]['label']} to "
        f"{tests[-1]['label']} ({student_count} students).pdf"
    )
