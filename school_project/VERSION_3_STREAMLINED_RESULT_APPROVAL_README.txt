VERSION 3 — STREAMLINED RESULT APPROVAL

Purpose
- Removes mandatory teacher/IT subject verification from publication.
- Gives Django administrators the final authority to approve, publish, disapprove and unpublish term results.
- Gives an assigned class teacher a class-level approval page. The teacher must explicitly confirm that the displayed class results match the handwritten broadsheet.
- Keeps verification audit/history tables for historical records, but they no longer gate publication.

Admin workflow
1. Django Administration > Results > Term results.
2. Filter by term and enrolled class.
3. Select the required student results.
4. Choose "Approve & publish selected results".
5. To reverse publication, select rows and choose "Disapprove & unpublish selected results".
6. Published rows have their old manual hold cleared so the print link is available.

Class teacher workflow
1. The teacher needs an existing teaching staff profile, linked teacher login, and active Class teacher assignment for the relevant session/class.
2. Teacher Portal > Class teacher responsibilities > Review & publish class results.
3. Review totals, averages and positions against the handwritten broadsheet.
4. Tick the confirmation and publish the class.

Important
- This change removes the old verification publication trigger from both SQLite and PostgreSQL.
- Migration 0027 must be applied in production before administrator publication will work.
- No production migration or deployment has been run by this package.
- Administrator publication is an explicit override; the admin should check the selected term/class before publishing.
