"""Row-level security, composite tenant foreign keys and application-role grants.

Any later migration that adds a tenant-owned table must add the same policy and
grants; tests/test_tenancy.py fails if a policy or grant is missing.
"""

from django.conf import settings
from django.db import migrations

TENANT_TABLES = [
    "core_branch",
    "accounts_membership",
    "accounts_roleassignment",
    "audit_auditevent",
    "audit_chainhead",
]

SETTING = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"

# (table, column, referenced table)
COMPOSITE_FKS = [
    ("accounts_roleassignment", "membership_id", "accounts_membership"),
    ("accounts_roleassignment", "branch_id", "core_branch"),
    ("audit_auditevent", "branch_id", "core_branch"),
    ("audit_chainhead", "branch_id", "core_branch"),
]

GRANTS = {
    "SELECT": [
        "core_tenant", "auth_group", "auth_permission", "auth_group_permissions",
        "django_content_type", "django_migrations", "accounts_user_groups",
        "accounts_user_user_permissions",
    ],
    "SELECT, INSERT": ["audit_auditevent"],
    "SELECT, INSERT, UPDATE": [
        "accounts_user", "accounts_membership", "core_branch", "audit_chainhead",
    ],
    "SELECT, INSERT, UPDATE, DELETE": ["accounts_roleassignment", "django_session"],
}


def rls_sql() -> list[str]:
    statements = []
    for table in TENANT_TABLES:
        statements += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {SETTING}) WITH CHECK (tenant_id = {SETTING})",
        ]
    for table, column, target in COMPOSITE_FKS:
        statements.append(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_same_tenant "
            f"FOREIGN KEY (tenant_id, {column}) REFERENCES {target} (tenant_id, id) "
            "DEFERRABLE INITIALLY DEFERRED"
        )
    return statements


def apply_grants(apps, schema_editor):
    role = schema_editor.quote_name(settings.DB_APP_ROLE)
    schema_editor.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
    for privileges, tables in GRANTS.items():
        for table in tables:
            schema_editor.execute(f"GRANT {privileges} ON {table} TO {role}")
    schema_editor.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {role}")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
        ("accounts", "__first__"),
        ("audit", "__first__"),
        ("auth", "__latest__"),
        ("contenttypes", "__latest__"),
        ("sessions", "__latest__"),
    ]
    operations = [
        migrations.RunSQL(sql=rls_sql(), reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(apply_grants, migrations.RunPython.noop),
    ]
