"""
Combined student-report endpoints (the af_lms front door).

All routes are gated by the service API key (X-Api-Key). af_lms has already
authenticated + authorized the end user for the school; reporting only trusts
the shared secret. See docs/combined-reports-contract.md.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth.service_key import verify_service_key
from db.report_jobs_db import ReportJobsDB
from utils.report_jobs_api import present_job, queue_new_job, retry_job


# ---- request models -------------------------------------------------------
class SchoolRef(BaseModel):
    udise: Optional[str] = None
    code: Optional[str] = None
    name: Optional[str] = None


class StudentRef(BaseModel):
    user_id: Optional[str] = None
    student_id: Optional[str] = None
    apaar_id: Optional[str] = None


class CombinedReportRequest(BaseModel):
    session_id: str
    school: SchoolRef
    students: List[StudentRef] = Field(..., min_length=1)
    test_name: Optional[str] = None
    requested_by: Optional[str] = None


class CombinedReportsRouter:
    """Router for combined-report job submit/poll/list/retry."""

    def __init__(self, jobs_db: ReportJobsDB) -> None:
        self.__jobs_db = jobs_db

    @property
    def router(self):
        api_router = APIRouter(
            prefix="/reports/combined",
            tags=["combined-reports"],
            dependencies=[Depends(verify_service_key)],
        )
        jobs_db = self.__jobs_db

        @api_router.post("", status_code=202)
        def submit(payload: CombinedReportRequest):
            if not (payload.school.code or payload.school.udise):
                raise HTTPException(400, "school.code or school.udise is required")
            job = jobs_db.create_job(
                session_id=payload.session_id,
                school=payload.school.model_dump(),
                students=[s.model_dump() for s in payload.students],
                test_name=payload.test_name,
                requested_by=payload.requested_by,
            )
            return queue_new_job(jobs_db, job)

        @api_router.get("/{job_id}")
        def get_status(job_id: str):
            job = jobs_db.get_job(job_id)
            if not job:
                raise HTTPException(404, "Job not found")
            return present_job(job)

        @api_router.get("")
        def list_jobs(
            session_id: str = Query(...),
            school_code: str = Query(...),
        ):
            jobs = jobs_db.list_jobs(session_id, school_code)
            return {"jobs": [present_job(j) for j in jobs]}

        @api_router.post("/{job_id}/retry")
        def retry(job_id: str):
            job = jobs_db.get_job(job_id)
            if not job:
                raise HTTPException(404, "Job not found")
            return retry_job(jobs_db, job)

        return api_router
