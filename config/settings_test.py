"""Test settings: connect as the owner role, then tests switch to the app role."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-a-secret")
os.environ.setdefault("AUDIT_HMAC_KEY", "test-only-audit-key")
os.environ.setdefault("DB_USER", "lims_owner")
os.environ.setdefault("DB_PASSWORD", "dev-only-password")

from config.settings import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
