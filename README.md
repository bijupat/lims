# LIMS, Phase 1: tenancy, users, roles and audit

Multi-tenant Django application. Each lab has its own subdomain; PostgreSQL
row-level security keeps labs apart. No laboratory workflows exist yet.

## Setup on Windows 11 (PowerShell)

<!-- create new virtual environment -->

# Remove the old broken venv folder if it still exists

Remove-Item -Recurse -Force venv -ErrorAction SilentlyContinue

# Create and activate the new virtual environment

py -3.13 -m venv venv
.\venv\Scripts\Activate.ps1

# Reinstall your project packages

pip install -r requirements.txt

Needs PostgreSQL (18 intended; tested on 16; 15 is the minimum) and
[uv](https://docs.astral.sh/uv/).

```powershell
psql -U postgres -f deploy\create_roles.sql   # edit the passwords first
Copy-Item .env.example .env                   # then edit .env
uv sync

# Migrations and platform commands use the owner role.
$env:DB_USER="lims_owner"; $env:DB_PASSWORD="dev-only-password"
uv run python manage.py migrate
$env:SEED_PASSWORD="choose-a-12+-char-password"
uv run python manage.py seed_demo

# The web server must use the restricted app role.
Remove-Item Env:DB_USER, Env:DB_PASSWORD
uv run python manage.py runserver
```

Open http://alpha.localhost:8000/ (user `alpha.admin`) or
http://beta.localhost:8000/ (user `beta.admin`).

On Ubuntu the steps are the same with `export NAME=value`.

## Checks

```powershell
uv run pytest
uv run ruff check . ; uv run mypy apps config tests
```

## Platform commands (owner role)

```
manage.py create_tenant <slug> "<name>" --admin <username>
manage.py add_branch <slug> <code> "<name>" --admin <existing member>
manage.py verify_audit          # also prints chain heads; store them off the server
manage.py changepassword <user> # recovery for multi-lab accounts, after identity checks
```

## Production (Ubuntu)

Install gunicorn into the virtual environment, run `collectstatic`, and see
`deploy/`. Do not run the `GRANT lims_app TO lims_owner` line, and drop
`CREATEDB` from `lims_owner`. Run `verify_audit` daily.

## Rules for later phases

- Every new tenant-owned model inherits `TenantOwned`. Its migration must add
  the RLS policy, composite foreign keys and app-role grants.
  `tests/test_tenancy.py` fails if a policy or SELECT grant is missing.
- Call services inside a tenant context. Worker threads set their own with
  `tenant_context()`.
- `accounts_user` is global and not covered by RLS: reach users only through
  `Membership`.

## Not implemented yet

- MFA, sign-in rate limiting and account lockout. **Needed before production.**
- HPR verification is a manual, recorded check. No ABDM API is called.
- Reactivating an ended membership, or moving a non-consultant to another lab.
- Branch create and edit screens (command only), audit viewer screen.
- Auditing of record views (there are no patient records yet).
- HTMX is not used by any Phase 1 screen; it arrives with the worklists.
- Worker process and outbox (first needed with report delivery).
