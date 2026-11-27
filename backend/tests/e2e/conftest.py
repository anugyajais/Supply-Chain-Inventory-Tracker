"""
Fixtures for Playwright browser tests.

`live_server` (from pytest-django) starts the real Django app on a random port
against the test database. Playwright drives a headless Chromium against it.
"""
import os
import re

import pytest
from django.contrib.auth.models import User

from tests.conftest import PASSWORD

# Playwright's sync API runs an event loop; this lets the test thread still use
# the Django ORM for setup and assertions. Safe here: tests are single-threaded.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


@pytest.fixture
def page(page, live_server):
    """Playwright page with a base URL, hermetic network and short timeouts."""
    # Block third-party CDNs (Bootstrap) so tests don't depend on the internet.
    page.route(re.compile(r"^https?://(?!localhost|127\.0\.0\.1)"), lambda route: route.abort())
    page.set_default_timeout(5_000)
    page.base = live_server.url
    return page


@pytest.fixture
def e2e_operator(transactional_db):
    return User.objects.create_user("operator", "op@test.local", PASSWORD)


@pytest.fixture
def e2e_admin(transactional_db):
    return User.objects.create_superuser("admin", "admin@test.local", PASSWORD)


@pytest.fixture
def login(page):
    def _login(username, password=PASSWORD):
        page.goto(f"{page.base}/login/")
        page.locator('input[name="username"]').fill(username)
        page.locator('input[name="password"]').fill(password)
        page.get_by_role("button", name="Log In").click()
    return _login
