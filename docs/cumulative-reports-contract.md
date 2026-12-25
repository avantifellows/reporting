# Cumulative student reports: the af_lms ↔ reporting contract

One PDF for a cohort (School + program + grade + exam): every student's cumulative report over the cohort's last 2-9 big tests,
2 A4 pages each. af_lms (`src/lib/reporting-service.ts`) picks the tests and sends the roster; the job runs on the combined
reports' queue, worker, `report_jobs` table and bucket. Keep this file in sync if either side changes.

Same `X-Api-Key`, statuses, presigned `download_url` and retry rules as `combined-reports-contract.md`.

## Submit: `POST /reports/cumulative` → 202 `{job_id, status}`
```jsonc
{
  "anchor_session_id": "EMRSStudents_…",      // last session of the latest test; label only
  "tests": [                                    // oldest first
    { "cms_test_id": "17041", "session_ids": ["EMRSStudents_…"], "test_ids": ["6b01…"],
      "name": "JNV-G12-FST-01-JEE Main (AIAT-05)", "label": "AIAT-05", "date": "2026-11-21" }
  ],
  "design": "jee",                              // "jee" | "neet"
  "grade": 12,
  "academic_year": "2026-2027",
  "program": "EMRS CoE",
  "chapter_scope": "high_only",                 // G12; "all_with_priority" for G11, both designs
  "school": { "udise": "…", "code": "…", "name": "…" },
  "students": [ { "user_id": "…", "student_id": "…", "apaar_id": null, "mentor_name": "…" } ],  // mentor_name null = hide the line
  "requested_by": "…"
}
```
- One test can have several sessions (batches, a re-sit, or a retest of the same paper). Use each student's **latest** sitting, as Gurukul's
  report does.
- Skip a roster student with no sitting in any of these tests and count them as missing: a student with no stream is sent for both
  exams.
- `label` can repeat (two papers both called AIET-01): on the page use "Test 1 = AIET-01 (20 May)", as the template does.
- At most 9 tests (`MAX_TESTS`): the cohort's last 9. Print exactly these, in this order; don't pick tests again. A student who missed one gets
  an "Absent" column.

## List: `GET /reports/cumulative?school_code=&program=&grade=&design=&academic_year=` → `{jobs: [...]}`, newest first
By cohort, **not by session_id**: two programs can share a School and a session, and the last report must
stay downloadable after a new test. The `session_school_index` GSI key holds
`cumulative#{school_code}#{program}#{grade}#{design}#{academic_year}`.

## Job record (list, `GET /{job_id}`, retry)
The combined record's fields plus `school_code`, `program`, `grade`, `design`, `academic_year` and `tests` (as submitted).
**Never return `students`** (the roster and mentor names), as combined does with `_HIDDEN`. af_lms compares
`tests[].session_ids` with the current list to decide "already generated", and checks school_code/program/grade before a retry.

A job unfinished after an hour without an update is returned as `errored` and can be retried, so a crashed run never blocks the
cohort (combined reports too).

## The report
Same builder and template as the per-student report Gurukul links to (`/reports/cumulative_report/{user_id}`), from the
`student_quiz_reports_v2` docs; no BigQuery. A student who wrote all the tests gets the same numbers in both. Differences:
- The tests are the cohort's, so a missed one is "Absent". Gurukul shows the student's own last 9 instead.
- The mentor's name, and the student ID when two students in the batch share a name.
- `chapter_scope` decides the chapter list (Gurukul lists all chapters for grade 11 JEE only).
- Each page is shrunk until it fits its sheet (`utils/cumulative_batch.py`).
- Not built: NEET ranks.

S3 key: `cumulative-reports/{school_code}/{job_id}.pdf`.

## Deploy order
Either first. Until the endpoint exists the list answers 404 and af_lms hides the card. An empty list must be 200 `{"jobs": []}`.
