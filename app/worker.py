"""
Report-job worker (combined and cumulative reports) — a separate, SQS-triggered
Lambda (handler `worker.lambda_handler`). Shares the reporting code bundle but not the FastAPI
app. One SQS message = one job_id.

Per combined job: load it, walk queued→processing, read the session's AIET v2.0 docs from
DynamoDB, filter to the school roster (3-way id match), render each via the AIET
template + html_to_pdf, merge with pypdf, upload to S3, mark done. A cumulative
job (kind "cumulative") walks the same steps over several tests' sessions; see
utils/cumulative_batch.py.

On a processing error we mark the job `errored` and DELETE the message (return
normally) so the user drives retry from the UI — we don't want SQS auto-retrying
a deterministic failure. The queue's redrive policy / DLQ is the backstop for the
truly stuck case (timeout/OOM where we never got to mark errored).
"""

import json

from internal.db import initialize_reports_db
from db.reports_db import ReportsDB
from db.report_jobs_db import (
    CUMULATIVE,
    DONE,
    ERRORED,
    PROCESSING,
    STARTED,
    ReportJobsDB,
)
from utils.combined_report import filter_docs_to_roster, build_combined_pdf
from utils.cumulative_batch import (
    build_cumulative_pdf,
    build_student_reports,
    pdf_filename,
    roster_docs,
)
from utils.s3_storage import build_key, upload_pdf

# Module-scope init so warm invocations reuse the clients.
_resource = initialize_reports_db()
_reports_db = ReportsDB(_resource)
_jobs_db = ReportJobsDB(_resource)


def _run_combined(job: dict):
    """One test: each student's existing single-test report, merged."""
    session_id = job["session_id"]
    v2_docs = _reports_db.get_all_session_reports_v2(session_id)
    matched, missing = filter_docs_to_roster(v2_docs, job.get("students") or [])
    if not _start_rendering(job, len(matched), missing, "in this test"):
        return
    pdf_bytes, _ = build_combined_pdf(matched)
    _finish(job, build_key(session_id, job["school_code"], job["job_id"]), pdf_bytes)


def _run_cumulative(job: dict):
    """The cohort's last tests: one 2-page report per student, merged."""
    docs_per_test = [
        [
            doc
            for session_id in test["session_ids"]
            for doc in roster_docs(
                _reports_db.iter_session_reports_v2(session_id), job["students"]
            )
        ]
        for test in job["tests"]
    ]
    reports = build_student_reports(job, docs_per_test)
    missing = len(job["students"]) - len(reports)
    if not _start_rendering(job, len(reports), missing, "in these tests"):
        return
    key = f"cumulative-reports/{job['school_code']}/{job['job_id']}.pdf"
    pdf_bytes = build_cumulative_pdf(reports)
    _finish(job, key, pdf_bytes, pdf_filename(job, len(reports)))


def _start_rendering(job: dict, matched: int, missing: int, where: str) -> bool:
    """Record who was found. False, with the job errored, if nobody was."""
    _jobs_db.update(
        job["job_id"], status=PROCESSING, matched_count=matched, missing_count=missing
    )
    if matched:
        return True
    _jobs_db.update(
        job["job_id"],
        status=ERRORED,
        error=f"No matching student reports found for this school {where}.",
    )
    return False


def _finish(job: dict, key: str, pdf_bytes: bytes, filename: str = None):
    upload_pdf(key, pdf_bytes, filename)
    _jobs_db.update(job["job_id"], status=DONE, s3_key=key, error=None)
    print(f"[worker] job {job['job_id']} done: key={key}")


def _process_job(job_id: str):
    job = _jobs_db.get_job(job_id)
    if not job:
        print(f"[worker] job {job_id} not found; skipping")
        return
    if job.get("status") == DONE:
        print(f"[worker] job {job_id} already done; skipping")
        return

    try:
        _jobs_db.update(job_id, status=STARTED)
        if job.get("kind") == CUMULATIVE:
            _run_cumulative(job)
        else:
            _run_combined(job)
    except Exception as e:  # noqa: BLE001 — record any failure as a retryable error
        print(f"[worker] job {job_id} failed: {e}")
        _jobs_db.update(job_id, status=ERRORED, error=str(e)[:500])


def lambda_handler(event, context):
    for record in event.get("Records", []):
        try:
            body = json.loads(record["body"])
        except (KeyError, ValueError):
            print(f"[worker] bad SQS record, skipping: {record!r}")
            continue
        job_id = body.get("job_id")
        if not job_id:
            print(f"[worker] no job_id in message body: {body!r}")
            continue
        _process_job(job_id)
    return {"ok": True}
