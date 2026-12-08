RESULT PRESENTATION UPDATE
==========================

Overlay these files onto the existing school_project folder.

Files included:
- templates/partials/result_sheet.html
- apps/results/views.py
- static/css/base.css

Changes:
1. Keeps the existing Mater Domini result-sheet identity and academic result table.
2. Replaces the digitally populated psychomotor/social rating display on printed sheets with blank handwritten assessment grids.
3. Adds Psychomotor Development and Behavioural/Affective Development tables. Both have A, B, C and D marking columns.
4. Uses the requested interpretation: A = Excellent, B = Good, C = Fair, D = Very Bad.
5. Adds a blank Form/Class Teacher phone-number line.
6. Adds compact A4 portrait print styling shared by individual and whole-class result printing.

The behavioural items follow the supplied PDF page 1. Psychomotor items are a practical print-form set:
Handwriting, Drawing, Handwork/Craft, Sports/Physical Skills, Hand-Eye Coordination,
Use of Tools, Practical Skills, Musical Skills.

No database schema or migration changes are included. Existing digital psychomotor rating records are not deleted; they are simply not displayed on these printed result sheets.

After overlay:
    python manage.py check
    python manage.py test apps.results.tests.StaffPrintViewTests
    python manage.py test

Then check both an individual result and a whole-class print preview. Print settings should be A4, Portrait, with browser headers/footers disabled if they are enabled.

Validation note:
Python syntax compilation and ZIP integrity were checked here. Django tests and visual print-preview checks must be run in your local project.
