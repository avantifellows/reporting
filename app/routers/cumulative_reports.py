"""
Cumulative student-report endpoints (the af_lms front door): one PDF with every
student's report over the cohort's last tests, which af_lms picks.

Gated by the service API key, like the combined reports, and run by the same
queue and worker. See docs/cumulative-reports-contract.md.
"""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth.service_key import verify_service_key
from db.report_jobs_db import CUMULATIVE, ReportJobsDB
from routers.combined_reports import SchoolRef, StudentRef
from utils.cumulative_report import MAX_TESTS, MIN_TESTS
from utils.report_jobs_api import present_job, queue_new_job, retry_job

Design = Literal["jee", "neet"]


class CumulativeTest(BaseModel):
    cms_test_id: Optional[str] = None
    session_ids: List[str] = Field(..., min_length=1)
    test_ids: List[str] = []
    name: str
    label: str
    date: str


class CumulativeStudent(StudentRef):
    mentor_name: Optional[str] = None


class CumulativeReportRequest(BaseModel):
    anchor_session_id: str
    tests: List[CumulativeTest] = Field(..., min_length=MIN_TESTS, max_length=MAX_TESTS)
    design: Design
    grade: int
    program: str
    academic_year: str
    chapter_scope: Literal["high_only", "all_with_priority"]
    school: SchoolRef
    students: List[CumulativeStudent] = Field(..., min_length=1)
    requested_by: Optional[str] = None


def _cohort_key(school_code, program, grade, design, academic_year) -> str:
    """Jobs are listed by cohort, not by session: the last report must stay
    downloadable after a new test, and two programs can share a session."""
    return f"{CUMULATIVE}#{school_code}#{program}#{grade}#{design}#{academic_year}"


class CumulativeReportsRouter:
    """Router for cumulative-report job submit/poll/list/retry."""

    def __init__(self, jobs_db: ReportJobsDB) -> None:
        self.__jobs_db = jobs_db

    @property
    def router(self):
        api_router = APIRouter(
            prefix="/reports/cumulative",
            tags=["cumulative-reports"],
            dependencies=[Depends(verify_service_key)],
        )
        jobs_db = self.__jobs_db

        def _get_job(job_id: str) -> dict:
            job = jobs_db.get_job(job_id)
            if not job or job.get("kind") != CUMULATIVE:
                raise HTTPException(404, "Job not found")
            return job

        @api_router.post("", status_code=202)
        def submit(payload: CumulativeReportRequest):
            if not payload.school.code:
                raise HTTPException(400, "school.code is required")
            job = jobs_db.create_job(
                session_id=payload.anchor_session_id,
                school=payload.school.model_dump(),
                students=[s.model_dump() for s in payload.students],
                test_name=payload.tests[-1].name,
                requested_by=payload.requested_by,
                list_key=_cohort_key(
                    payload.school.code,
                    payload.program,
                    payload.grade,
                    payload.design,
                    payload.academic_year,
                ),
                extra={
                    "kind": CUMULATIVE,
                    "tests": [t.model_dump() for t in payload.tests],
                    "design": payload.design,
                    "grade": payload.grade,
                    "program": payload.program,
                    "academic_year": payload.academic_year,
                    "chapter_scope": payload.chapter_scope,
                },
            )
            return queue_new_job(jobs_db, job)

        @api_router.get("/{job_id}")
        def get_status(job_id: str):
            return present_job(_get_job(job_id))

        @api_router.get("")
        def list_jobs(
            school_code: str = Query(...),
            program: str = Query(...),
            grade: int = Query(...),
            design: Design = Query(...),
            academic_year: str = Query(...),
        ):
            key = _cohort_key(school_code, program, grade, design, academic_year)
            return {"jobs": [present_job(j) for j in jobs_db.list_jobs_by_key(key)]}

        @api_router.post("/{job_id}/retry")
        def retry(job_id: str):
            return retry_job(jobs_db, _get_job(job_id))

        return api_router
