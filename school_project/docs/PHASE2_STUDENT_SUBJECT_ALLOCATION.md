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
session and classroom apply to every row.

The upload is previewed and must be explicitly confirmed. The confirmation
creates all rows in one database transaction. Invalid rows, duplicate rows,
inactive matches, unsupported Senior arm C records, missing catalogues and
admission allocation conflicts prevent the batch from being committed.

The CSV route cannot create scores, term results, annual results or
BROADSHEET records.
