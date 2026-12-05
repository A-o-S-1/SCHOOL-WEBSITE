# Deployment Checklist — Mater Domini Schools Website

This is a practical, in-order checklist for taking the public website and
the IT Staff results dashboard from development to production. Work
through it top to bottom the first time you deploy; keep it handy for
future redeploys too.

## Recommended timeline for your launch

Given you're aiming for roughly two weeks out, here's the order that
minimizes risk:

1. **Days 1–3: Choose hosting, provision Postgres, point the domain** (steps 1–3 below). Domain DNS propagation can take hours, so start this immediately even if nothing else is ready.
2. **Days 3–5: Deploy the code with demo/seed data still in place**, run through the full verification checklist (step 8) against that demo data first. It's much easier to spot a bug in a placeholder result than to debug live while parents are watching.
3. **Days 5–10: Enter real data** (step 7b) — use authorized manual registration and Django Admin result entry, checking each record and print before moving to the next.
4. **Days 10–12: Create IT staff accounts**, test dashboard access and print a small set of real results before wider use.
5. **Days 12–14: Final full verification pass, then publish results and announce the site.** Keep the old system available in parallel for a few days as a fallback in case something unexpected comes up.

## 1. Current hosting arrangement

The live school website is hosted on Render. Supabase provides the production
PostgreSQL database and the S3-compatible object storage used for uploaded
media. The Django production settings are environment-driven
(`config/settings/prod.py`). Keep production credentials in the Render
Environment settings; never commit them or put them in this document.

## 2. Get a Postgres database

Production uses PostgreSQL, not the SQLite file you've been developing
with (SQLite is fine for one developer on one laptop; it is not safe for
a live site with concurrent users). Most hosts above offer a Postgres
add-on. You'll get a `DATABASE_URL` connection string from whichever
host you choose — keep it, you need it in step 4.

## 2b. Persistent media storage

The production settings support Supabase Storage through its S3-compatible
API. When all six `AWS_*` storage variables are present in Render, Django uses
`storages.backends.s3.S3Storage`; otherwise it falls back to local disk, which
is ephemeral on the Render free plan.

Verify that these variables are configured in the Render service:

- `AWS_STORAGE_BUCKET_NAME`
- `AWS_S3_ENDPOINT_URL`
- `AWS_S3_REGION_NAME`
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `AWS_S3_CUSTOM_DOMAIN`

Get their actual values from the Supabase Storage S3 configuration. Do not
paste credentials into chat, source files or Git. Existing objects in Supabase
Storage are separate from the application source ZIP and are not changed by a
code deployment.

## 3. Buy/point the domain

Point `materdominischool.com.ng` (and `www.` if you use it) at your
server or hosting platform's IP/CNAME, per your host's instructions.
This can take a few hours to propagate — do it early.

## 4. Set environment variables

None of these live in code — set them on your server or hosting
platform's dashboard:

| Variable | Value |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_SECRET_KEY` | A long random string — **generate a fresh one**, don't reuse the dev one. Run: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DJANGO_DEBUG` | `False` (or leave unset — False is the default) |
| `DJANGO_ALLOWED_HOSTS` | `materdominischool.com.ng,www.materdominischool.com.ng` |
| `DATABASE_URL` | The Supabase PostgreSQL connection string |
| `AWS_STORAGE_BUCKET_NAME` | Supabase Storage bucket name |
| `AWS_S3_ENDPOINT_URL` | Supabase project's S3-compatible Storage endpoint |
| `AWS_S3_REGION_NAME` | Region shown in Supabase Storage S3 settings |
| `AWS_ACCESS_KEY_ID` | Supabase Storage S3 access key |
| `AWS_SECRET_ACCESS_KEY` | Supabase Storage S3 secret key |
| `AWS_S3_CUSTOM_DOMAIN` | Public object URL base for the configured bucket |

`.env.example` in the repo shows this same list — copy it as a starting
point, never commit the real filled-in version.

## 5. Install dependencies and run migrations

```bash
pip install -r requirements/prod.txt
python manage.py migrate
python manage.py createsuperuser
```

Migration `0005` adds session-specific student enrollments, per-session/class
admission-number sequences, an optional stable school Student ID, and the
narrow `register_students` permission. It removes global uniqueness from the
legacy `Student.admission_number` field but preserves its existing values.
It does not create active enrollments from legacy `Student.current_class` or
`Student.admission_number` snapshots. Instead, it records every existing
student in the Enrollment Reconciliation Issues admin report, including
inactive students and records with missing placement data. Verify the
appropriate session class and admission number against a trusted register
before creating an enrollment. Existing Student and result records remain
unchanged. No new Render environment variables are required.

Before production migration, take a Supabase backup and test on staging.
Reconcile all reported records against the correct session registers. Older
per-session numbers are not present in the old schema; recover them only from
trusted historical registers and review them before importing. Do not assume a
student's latest `current_class` describes any previous session. Assign
`results.register_students` only to approved registrar accounts/groups; IT
Staff receives registration access through its existing dashboard permission.

Do not rely on a Render service Shell; it is not available on every plan.
Use the Render dashboard's configured deployment/start command. If the service
start command is `python manage.py migrate --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`, Django applies pending migrations before Gunicorn starts. Review and approve the migration plan before deploying any production change. The existing `build.sh` installs dependencies and runs `collectstatic`.

### Migration rollback and recovery

Migration `0005` is additive, but reversing it is not a substitute for a data
restore. Reversal removes session enrollment, admission-sequence,
reconciliation, and stable-Student-ID schema; it may also encounter live data
created after the forward migration. If duplicate or conflicting legacy
`Student.admission_number` values exist, restoring the original global
uniqueness constraint can fail. Migration `0007` and `0008` enforce
reconciliation resolution, constraints, and triggers and must be reversed only
by a planned migration procedure.

For a future failed deployment:

1. Stop writes and take an application-consistent database backup.
2. Prefer deploying the previous application code and restoring from that
   backup over reversing migrations with live reconciliation or enrollment
   data.
3. If a forward-only schema fix is required, create a new forward migration
   after reviewing backup data; do not edit migration `0005`, `0006`, `0007`,
   or `0008` after they have been applied.
4. Test reversal and restoration against a disposable staging copy first.
5. Document which records changed and verify students, enrollments, results,
   and reconciliation issues after restoration.

Then load starter content (real school info + placeholder demo entries
you'll replace via `/admin/`):

```bash
python manage.py seed_demo_data
```

## 6. Collect static files

**This step is easy to forget and the site will look broken without it**
(unstyled HTML, no logo) — WhiteNoise requires a build manifest that only
`collectstatic` generates:

```bash
python manage.py collectstatic --noinput
```

Re-run this every time you deploy new CSS/JS/image changes.

**Same requirement applies to running the automated tests.** Django's test
runner always forces `DEBUG=False` internally, regardless of your settings
file — so `python manage.py test` hits the exact same "no static manifest"
error described above if `collectstatic` hasn't been run at least once.
Run `python manage.py collectstatic --noinput` before `python manage.py test`
in any fresh environment (a new dev machine, CI, etc.).

## 7. Run with Gunicorn (if self-hosting, not using a PaaS)

```bash
gunicorn config.wsgi:application --bind 0.0.0.0:8000
```

Put Nginx in front of it as a reverse proxy + HTTPS terminator. A
minimal Nginx config:

```nginx
server {
    listen 80;
    server_name materdominischool.com.ng www.materdominischool.com.ng;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name materdominischool.com.ng www.materdominischool.com.ng;

    ssl_certificate     /etc/letsencrypt/live/materdominischool.com.ng/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/materdominischool.com.ng/privkey.pem;

    location /static/ {
        alias /path/to/school_project/staticfiles/;
    }
    location /media/ {
        alias /path/to/school_project/media/;
    }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Use [Certbot](https://certbot.eff.org/) for a free Let's Encrypt
certificate. `SECURE_SSL_REDIRECT` and friends are already turned on in
`prod.py`, so once HTTPS is live, HTTP will auto-redirect.

## 7b. Import and verify results before launch

You're rebuilding real result data for JSS1–SS3 (all arms) for the
current session. Do this **on the production database, after deploying
but before announcing the site**, in this order:

1. Log into `/admin/` with the real superuser account (not the demo one).
2. Create students and verified session enrolments through `/staff/register-student/`
   or the authorized Django Admin registration workflow.
3. Enter result data through authorized Django Admin/manual result controls.
   After all classes are complete, run `python manage.py recalculate_positions`
   once as a sanity check.
4. In Django Admin, create each IT account and assign it to the `IT Staff`
  group. Do not mark the account as staff or superuser; the dashboard
  permission is sufficient and does not grant Django Admin access.
5. Sign in at `/staff/login/`, select class, session and term in
  `/staff/dashboard/`, and verify individual and class print previews.

The public scratch-card workflow is retired. `/check-result/` is no longer
a valid route. IT staff use the dashboard; the superuser retains full
Django Admin access.

**Do not run `seed_demo_data` or `seed_results_demo_data` on the
production database.** Those are for local development only — they
create fictional students, sample news, and placeholder staff entries
that have no business on the live site. On production, only ever run
`migrate` and then enter real data through authorized manual registration and Django Admin result controls.

## 8. Verify before telling anyone the site is live

- [ ] Visit every page: `/`, `/about/`, `/academics/`, `/admissions/`, `/staff/`, `/management/`, `/gallery/`, `/news/`, `/events/`, `/contact/`
- [ ] Submit the Admissions inquiry form and the Contact form — confirm both save (check `/admin/`)
- [ ] Log into `/admin/` and replace every `[Placeholder ...]` entry (staff bios, sample news/events) with real content — search the admin for `[Placeholder` and `[Sample` to find every one
- [ ] Upload the school's real photos in Gallery, staff photos in Staff Directory
- [ ] Confirm `/check-result/` is retired and the public site links to `/staff/login/`, not Django Admin
- [ ] Sign in with an IT account, confirm dashboard access, student search and filters, and print an individual result
- [ ] Print a class batch and confirm each student's sheet starts on a new page; printer margins can differ from browser preview
- [ ] Confirm an IT account cannot access `/admin/`, while the superuser can
- [ ] Confirm HTTPS works and HTTP redirects to it
- [ ] Confirm `/admin/` requires login and isn't publicly browsable
- [ ] Check the site on an actual phone, not just a resized browser window
- [ ] Visit a nonsense URL (e.g. `/asdf/`) and confirm the custom "Page Not Found" page shows, not a raw Django error
- [ ] Check `/sitemap.xml` and `/robots.txt` both load and list the real domain (not `127.0.0.1`)
- [ ] Run `python manage.py check --deploy` against your production settings — it should report zero issues; if anything shows up, fix it before announcing the site is live
- [ ] Confirm no `[Demo ...]`/fictional student data from `seed_results_demo_data` exists on production — that command should never have been run there

## 9. Ongoing maintenance

- **Backups**: set up automatic daily Postgres backups through your host — this is more important than almost anything else on this list. Losing the database means losing every result, staff profile, and news post.
- **Updating content**: authorized administrators manage site content and imports via `/admin/`; IT accounts use `/staff/dashboard/` for student result retrieval and printing.
- **Deploying code changes**: push the reviewed code, verify the Render build and start commands, take/confirm a Supabase backup, and deploy through Render. The configured start command should apply reviewed migrations before Gunicorn starts; `build.sh` runs `collectstatic`.
- **Rotating the SECRET_KEY**: only if you suspect it's been exposed — rotating it invalidates all active sessions (everyone gets logged out) but not stored data.
