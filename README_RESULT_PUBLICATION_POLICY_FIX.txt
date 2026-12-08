RESULT PUBLICATION POLICY FIX

This overlay aligns the model validation and regression test with the approved
streamlined workflow: incomplete TermResult records may be published by staff
who are authorised through the application approval workflow.

Files:
- school_project/apps/results/models.py
  Removes the obsolete model-level prohibition on publishing incomplete results.
- school_project/apps/results/tests.py
  Replaces the obsolete test expecting publication to fail with a test confirming
  that publication is permitted and that the removed database trigger does not
  reject it.

No migration is included. This assumes migration 0028_remove_incomplete_publication_gate
has already been applied, as in the latest deployed project history.

After extracting over the existing project, run:
  python manage.py check
  python manage.py test apps.results.tests.Phase2SubjectAllocationTests.test_incomplete_term_result_can_be_published
  python manage.py test

The assistant environment cannot run this project's Django suite; run these
commands in the project's virtual environment before committing/deploying.
