"""What the combined and cumulative report-job routes share: shaping a job for the
API, queueing it, and retrying it."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException

from db.report_jobs_db import DONE, ERRORED
from utils.job_queue import enqueue_job
from utils.s3_storage import presigned_url

# Fields we don't ship back to the UI on every poll: the roster can be large, and
# a cumulative job's carries mentor names. Kept in DynamoDB, dropped here.
_HIDDEN = {"students", "session_school"}

# The worker stops after 15 minutes, and each attempt touches the job. One this
# quiet died without being marked errored (timeout, out of memory, lost message).
_STUCK_AFTER = timedelta(hours=1)
_STUCK_ERROR = "The report stopped before it finished. Please retry."


def _is_stuck(job: dict) -> bool:
    if job.get("status") in (DONE, ERRORED) or not job.get("updated_at"):
        return False
    updated = datetime.fromisoformat(job["updated_at"].replace("Z", "+00:00"))
    return datetime.now(timezone.utc) - updated > _STUCK_AFTER


def _jsonable(obj):
    """DynamoDB returns Decimal; make a job record JSON-serializable."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    return obj


def present_job(job: dict) -> dict:
    """The job as the API returns it. A stuck job is shown as errored, so it can be
    retried and doesn't block new reports for good."""
    out = {k: _jsonable(v) for k, v in job.items() if k not in _HIDDEN}
    if _is_stuck(job):
        out.update(status=ERRORED, error=_STUCK_ERROR)
    if job.get("status") == DONE and job.get("s3_key"):
        try:
            out["download_url"] = presigned_url(job["s3_key"])
        except Exception:
            out["download_url"] = None
    else:
        out["download_url"] = None
    return out


def _enqueue(jobs_db, job_id: str) -> None:
    try:
        enqueue_job(job_id)
    except Exception as e:
        jobs_db.update(job_id, status=ERRORED, error=f"enqueue failed: {e}")
        raise HTTPException(502, "Could not queue the report job")


def queue_new_job(jobs_db, job: dict) -> dict:
    _enqueue(jobs_db, job["job_id"])
    return {"job_id": job["job_id"], "status": job["status"]}


def retry_job(jobs_db, job: dict) -> dict:
    if job.get("status") != ERRORED and not _is_stuck(job):
        raise HTTPException(409, "Only errored jobs can be retried")
    jobs_db.bump_retry(job["job_id"], int(job.get("retry_count") or 0))
    _enqueue(jobs_db, job["job_id"])
    return present_job(jobs_db.get_job(job["job_id"]))
