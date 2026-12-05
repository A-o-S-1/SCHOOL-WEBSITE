# Phase 2 Student and Subject Registration

## Subject allocation

Junior Secondary (JSS1-JSS3) arms A, B and C receive the 16 same subjects:

1. Agricultural Science
2. Basic Technology
3. Business Studies
4. C.C.A
5. C.R.S
6. Catholic Social Teaching
7. Digital Technologies
8. English Studies
9. History
10. Home Economics
11. Intermediate Science
12. Literature-in-English
13. Mathematics
14. P.H.E
15. Citizenship & Social Studies
16. Technical Drawing

Senior Science arm A receives English Studies, Mathematics, Biology, Chemistry,
Physics, Agricultural Science, Digital Technology, Citizenship & Heritage
Studies, C.R.S, Geography, Health Science, Livestock Farming and Catholic
Social Teaching.

Senior Humanities arm B receives English Studies, Mathematics, Economics,
Government, C.R.S, Literature, Commerce, Financial Accounting, History,
Livestock Farming, Digital Technology, Citizenship & Heritage Studies,
Catholic Social Teaching and Marketing.

Senior arm C has no automatic subject allocation. Its catalogue is intentionally
inactive until school-approved Business subjects are supplied.

The senior subject catalogue uses explicit track identities: five common Core
subjects, six Science-only subjects, seven Humanities-only subjects, and two
subjects shared by both arms (`Digital Technology` and `Livestock Farming`).
The legacy `arts` track value represents the Humanities B allocation; it does
not activate the unconfigured Business C arm. The shared subjects are stored
once in the catalogue with the `shared` track and are offered to both A and B.

Each `StudentEnrollment` stores separate `EnrollmentSubjectOffering` rows.
Status is `offered` or `not_offered`. It is not represented by a numeric score.
Zero remains a valid score only for a subject that is Offered.

## CSV registration

The registration-only CSV columns are:

```csv
school_student_id,surname,first_name,middle_name,gender,date_of_birth,guardian_name,guardian_phone
MDS-STABLE-001,Okafor,Ada,,F,,Guardian,0800000000
```

`school_student_id`, `surname`, and `first_name` are required. Existing
students must match a stable Student ID and are never overwritten. The selected
session and classroom apply to every row. For an existing student, preview
captures a canonical snapshot of the student identity, name, gender, date of
birth, guardian details and active state. Confirmation rejects the batch if
that record changes after preview, if the Student ID is reassigned, or if a
new record with that ID appears before confirmation.

The upload is previewed and must be explicitly confirmed. The confirmation
creates all rows in one database transaction. Invalid rows, duplicate rows,
inactive matches, unsupported Senior arm C records, missing catalogues and
admission allocation conflicts prevent the batch from being committed.

The CSV route cannot create scores, term results, annual results or
BROADSHEET records.

## Result completeness and publication

Only Offered subjects contribute to a student's term totals and average. A
score of zero is valid for an Offered subject. If any Offered subject has no
score entry, the term result is marked incomplete, has no aggregate, average
or class position, and is excluded from subject ranking and all term-result
print outputs. An incomplete term result cannot be published. Ranking is performed
before publication; published result entries are immutable, including their
original student/term context. Subject offerings are frozen once any term
result for that student/session is published. Database triggers enforce these
invariants for bulk ORM and direct SQL writes as well as ordinary model saves.
