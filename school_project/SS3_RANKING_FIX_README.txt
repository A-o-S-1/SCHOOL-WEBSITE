SS3 RESULT POSITION / RANKING FIX
=================================

WHAT THIS FIX CHANGES
- The shared position recalculation now includes complete results that have
  already been published. This lets an administrator repair blank/stale
  positions on existing published SS3 results without unpublishing them.
- The Approve & Publish admin action recalculates whole-class positions for
  each term represented in the selected results before publishing them.
- Ranking remains within each student's classroom for that academic session.
- Existing average calculation, subject eligibility, ties, and rank format are
  unchanged. Incomplete/scoreless results still receive no position.
- No database migration is required.

FILES TO REPLACE
1. apps/results/services.py
2. apps/results/admin.py
3. apps/results/tests.py

APPLYING THE OVERLAY
1. Make a backup copy of your current project folder.
2. Extract this ZIP into the project root (the folder containing manage.py).
   Allow the three files above to overwrite their existing counterparts.
3. Activate your local virtual environment and run:

   python manage.py check
   python manage.py test apps.results.tests.RecalculatePositionsServiceTests
   python manage.py test

4. If all tests pass, commit and deploy using your normal process.

REPAIRING THE ALREADY-PUBLISHED SS3 RESULTS
After deploying the fix:
1. Open Django Admin > Results > Term results.
2. Filter to the relevant academic term and SS3 class.
3. Select the SS3 result records (selecting all SS3 records for that term is
   recommended).
4. Choose "Recalculate positions & class averages (whole class)" and execute.

This action recalculates rankings across each affected term's full classroom,
not just the selected rows. It does not unpublish results or alter totals and
averages. It updates derived position/class-average fields only.

The next time you use "Approve & publish selected results", positions are
recalculated automatically before publication.

TESTING NOTE
The source files passed Python syntax compilation in the preparation
environment. Django is not installed in that environment, so the Django test
suite could not be executed here. Run the commands above in your project's
virtual environment before deployment.
