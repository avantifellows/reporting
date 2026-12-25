---
name: reports
description: Report data schemas (v1/v2/v3), the DynamoDB lookup chain, and template mapping. Load when working on any student quiz report endpoint or template.
triggers:
  - "student quiz report"
  - "v1 report"
  - "v2 report"
  - "v3 report"
  - "report schema"
  - "chapter"
  - "percentile"
edges:
  - target: context/architecture.md
    condition: when the wider request flow around reports is needed
  - target: context/auth.md
    condition: when the report is accessed via launch token
  - target: patterns/add-report-endpoint.md
    condition: when adding or modifying a report endpoint
last_updated: 2026-12-21
---

# Report Schemas & Lookup

## v1 — `student_quiz_reports` (DynamoDB)

- One item **per user per section**: PK `session_id`, SK `user_id-section` formatted as `"{user_id}#{section}"`; GSI `gsi_user_id` on `user_id`.
- Sections: `overall` plus subject sections; items carry metrics (`marks_scored`, `num_correct`, `percentile`, `rank`, …) and optional `chapter_wise_data`.
- Fetch: `ReportsDB.get_student_quiz_report(user_id, session_id)` — a `begins_with(f"{user_id}#")` query returning all section items.
- Rendered by `app/templates/student_quiz_report.html`; display names for metrics come from `ROW_NAMES` / `CHAPTER_WISE_ROW_NAMES` in `app/routers/student_quiz_reports.py`.

## v2 — `student_quiz_reports_v2` (DynamoDB)

- One item **per user per session**: PK `session_id` + `user_id`; GSI `user_id_index`. Nested dicts: `report_header`, `overall_performance`, `subject_performance`, plus `student_id` / `apaar_id` attributes.
- Rendered by `app/templates/student_quiz_report_v2.html` (display) or `student_quiz_report_v2_print.html` (for `?print=true` and PDFs).
- Quiz review link: built from `quiz_id`/`test_id` on the item, else derived from the session_id suffix (`session_id.rsplit("_", 1)[-1]`), and only when a verified launch token is on the request.

## Lookup chain (GET `/reports/student_quiz_report/{session_id}/{user_id}`)

1. v2 `get_item` by (session_id, user_id)
2. v2 query by session_id partition, filtering `student_id = :id OR (apaar_id = :id AND apaar_id <> "")` — handles logins by alternate identifiers; paginates through `LastEvaluatedKey`
3. v1 section query
4. `error.html` with 404 message

The student reports listing (`/reports/student_reports/{user_id}`) merges both tables — v1 items filtered to `overall` sections, skipping any session_id also present in v2. Each entry carries `test_name`, `test_session_id`, `percentile`, `rank`, `report_link`, `start_date`, plus `marks_scored` / `max_marks_possible` , `test_format` / `test_type` and `stream` (plus `course` on v2) — v1 keeps them flat on the overall row; v2 splits them between `overall_performance` and `report_header`; empty or `None` on rows predating them. `stream` is `engineering` / `medical` / `ca` / `clat`, the same values v3 maps to exam names. Gurukul's cutoffs screen reads the marks to place a score against the JEE cutoffs, the format to ignore anything that is not a full-length paper, and the stream to keep one exam's score away from another exam's cutoffs — a NEET nursing paper and a JEE Mains paper are both out of 300, so marks and format alone are not enough to tell them apart. Dropping or renaming any of them breaks it.

**`percentile` in the listing is not a percentile for v2 entries** — it is filled from `overall_performance.percentage`, the student's score as a percentage. v1 entries use the real `percentile` attribute. Anything that labels this field "percentile" in a UI shows v2 students the wrong number.

## v3 — enrichment on top of v1 (GET `/reports/student_quiz_report/v3/...`)

- Fetches v1 data, then BigQuery `student_profile_al` for `qualification_status`, `marks_to_qualify`, `chapter_curriculum`, `dpp_recommendation` (safe defaults on error).
- Stream detection from item `stream` field: `engineering→JEE`, `medical→NEET`, `ca→CA`, `clat→CLAT` (default JEE). "Advanced" in the test name switches JEE → JEE Advanced messaging; CA/CLAT get no motivational messages.
- Chapters are priority-ordered (High > Medium > Low) using `app/static/chapter_to_links.json`, keyed by chapter code (text before `-` in `chapter_name`), with `Priority_J`/`Priority_N` and `Link_J`/`Link_N` per stream.
- Rendered by `app/templates/student_quiz_report_v3.html`.

## Cumulative report (GET `/reports/cumulative_report/{user_id}`)

- Built only from the student's v2 docs (`get_student_reports_v2`, paginated). Logic in `app/utils/cumulative_report.py`; template `student_cumulative_report.html` (one template for screen, print and PDF; CSS is the approved "AIAT student report" design, JEE and NEET variants).
- Test pick: last 9 (`MAX_TESTS`, min 2) with `test_format` in major/full_syllabus/mock/part/previous_year, stream `engineering` or `medical` only (`REPORT_STREAMS`; CLAT, CA, CET/NDA, CUET tests are never picked, so a student with only those gets no report and no Gurukul card), `has_quiz_ended` not False, name without "baseline"/"advance", the G11/G12 in the name equal to the student's grade, same stream as the latest JEE/NEET big test; a repeated test name keeps the later sitting. Fewer than 2 -> `error.html`.
- Question counts are right + wrong + partial + skipped: v2 subject `total_questions` holds the whole paper's count (75 JEE / 180 NEET). Root cause: the quiz ETL Lambda stamps the quiz's question count on every row; fixed in etl-next `stg_test_results` (branch `fix/subject-total-questions`, 2026-11-03), but existing v2 docs keep the old value until re-emitted, so keep summing.
- Chapters are summed across tests by (subject, name). Old-system names ("12C20 - Electrochemistry") have the code prefix stripped so exact-name matches merge and take the current priority; other old chapters have no priority and drop out of the High-only tables. Every chapter is listed (no cap), on the web and in the PDF. JEE stays at 2 A4 pages; NEET runs to 3 (page 2 is allowed to grow; each subject table is kept whole). "What to do next" sits at the top of page 2.
- More than 3 tests (`many_tests`): Part 1's marks charts go two to a row (four across can't hold 9 three-digit marks: the row spilled sideways and the PDF converter shrank the whole page to ~60%), bars numbered 1..N over one "Test" caption, change line on one row; Part 2 shows only the last 3 tests written (`PART2_TESTS`; its comments compare the last two, and 9 rows per subject don't fit), and page 1 prints at `MANY_TESTS_P1_ZOOM` (JEE 0.84, NEET 0.76) instead of `PAGE_ZOOM`. 2-3 tests render exactly as before. Phones get one chart per row.
- Launch-token cookie prefix `cumulative_report_launch`, cookie path `/reports/cumulative_report`. PDF calls `convert_template_to_pdf(..., default_css=False)` so the converter's fallback CSS doesn't override the template.
- The student reports listing's JSON (`?format=json`) carries `has_cumulative_report` (`has_cumulative_report(v2_data)`, the same pick). Gurukul's Reports page shows its cumulative-report card only when it is true (gurukul #203 + follow-up).
- Not built: NEET AF ranks from the spec.

## Cumulative batch (POST `/reports/cumulative`)

- One PDF per cohort for af_lms, same builder and template as above (`build_cohort_student_report`). af_lms sends the tests (2-9), so a missed test is "Absent", and the mentor names. Wire format: `docs/cumulative-reports-contract.md`.
- Runs on the combined reports' queue, worker and `report_jobs` table; `kind: "cumulative"` tells the worker which to run. Jobs are listed by cohort, through a synthetic `session_school` key.
- Docs are matched to the roster by user_id, then student_id, then apaar_id. Stored docs hold `"nan"` for a missing apaar_id: skip blanks or strangers match (`BLANK_IDS`).
- `cumulative_batch.py` re-renders with a smaller zoom for whichever page spilled until the report is 2 pages, starting from the report's own `zoom_p1`/`zoom_p2`. Each student starts at full size, so one long report doesn't shrink the rest.
- A student who sat a test twice gets the later sitting, the same pick as Gurukul's report (`select_tests`). Docs are filtered to the roster as each page is read (`roster_docs`), because some sessions span many schools.

## Gotchas

- **None-guard numeric fields**: v2 upstream stores DynamoDB NULL for `percentage`/`accuracy` when a subject is fully skipped; `render_v2_report` zeroes them before the template's `format` filters. Extend `_NUMERIC_FIELDS` if templates start formatting new numeric attributes.
- `session_id`/`user_id` arrive URL-encoded — always `unquote` before querying.
- v1 wrapper methods raise `ValueError` (wrapping `ClientError`) on single-report lookups but return `[]` from listing methods — routers rely on both behaviors.
- Table names are hard-coded in `ReportsDB`; there is no staging DynamoDB table (staging points at prod data unless overridden).
- `QUIZ_AF_API_KEY` in `app/routers/student_quiz_reports.py` is a hard-coded, publicly visible key for quiz.avantifellows.org handoff links.
- **Form responses (`form_question_responses`)**: the viewer skips rows with `was_displayed` False (a conditional follow-up the student was not shown) before numbering, counting `total_questions` and building the AI-summary input, and shows `Other: <other_text>` for a single-choice-other answer. Rows without those fields render as before. As of 2026-10-21 nothing writes this table (the quiz ETL's DynamoDB upload was disabled in etl-data-flow `46e7610`; zero writes since 2026-05-31), so new forms show "No report found"; whoever re-enables the writer must store `was_displayed` (BOOL) and `other_text`.
