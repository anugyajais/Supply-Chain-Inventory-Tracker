"""
Authentication and access-control tests.

Covers session login for the web UI, JWT login/refresh for the API,
and who is allowed to reach which page.
"""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from inventory.models import Product
from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db

PROTECTED_PAGES = [
    "dashboard",
    "inventory_list",
    "order_list",
    "create_po",
    "add_product",
]


# --------------------------------------------------------------------------
# Session login (web UI)
# --------------------------------------------------------------------------
class TestSessionLogin:
    def test_login_page_renders(self, client):
        response = client.get(reverse("login"))
        assert response.status_code == 200
        assert b'name="username"' in response.content

    def test_valid_credentials_redirect_to_dashboard(self, client, operator_user):
        response = client.post(
            reverse("login"), {"username": "operator", "password": PASSWORD}
        )
        assert response.status_code == 302
        assert response.url == "/"

    @pytest.mark.parametrize(
        "username,password",
        [
            ("operator", "wrong-password"),
            ("no-such-user", PASSWORD),
            ("", ""),
            ("OPERATOR", PASSWORD),  # usernames are case-sensitive
        ],
    )
    def test_invalid_credentials_are_rejected(self, client, operator_user, username, password):
        response = client.post(reverse("login"), {"username": username, "password": password})
        assert response.status_code == 200  # re-renders the form, no redirect
        assert "_auth_user_id" not in client.session

    def test_inactive_user_cannot_log_in(self, client, operator_user):
        operator_user.is_active = False
        operator_user.save()
        client.post(reverse("login"), {"username": "operator", "password": PASSWORD})
        assert "_auth_user_id" not in client.session

    def test_logout_ends_session(self, operator_client):
        response = operator_client.post(reverse("logout"))
        assert response.status_code == 302
        # After logout, protected pages send you back to login
        assert operator_client.get(reverse("dashboard")).status_code == 302


@pytest.mark.parametrize("url_name", PROTECTED_PAGES)
def test_anonymous_user_is_redirected_to_login(client, url_name):
    response = client.get(reverse(url_name))
    assert response.status_code == 302
    assert reverse("login") in response.url


@pytest.mark.parametrize("url_name", PROTECTED_PAGES)
def test_logged_in_user_can_open_page(operator_client, url_name):
    assert operator_client.get(reverse(url_name)).status_code == 200


# --------------------------------------------------------------------------
# Role-based access: "Add User" is admin-only
# --------------------------------------------------------------------------
class TestAddUserIsAdminOnly:
    def test_admin_can_open_add_user(self, admin_client):
        assert admin_client.get(reverse("add_user")).status_code == 200

    def test_operator_is_bounced_from_add_user(self, operator_client):
        response = operator_client.get(reverse("add_user"))
        assert response.status_code == 302
        assert response.url.startswith("/")

    def test_operator_cannot_create_users_by_posting_directly(self, operator_client):
        # Skips the UI and calls the endpoint directly, like an attacker would
        operator_client.post(
            reverse("add_user"),
            {"username": "sneaky", "password1": "Xy!9-long-pass", "password2": "Xy!9-long-pass"},
        )
        assert not User.objects.filter(username="sneaky").exists()

    def test_admin_can_create_user(self, admin_client):
        admin_client.post(
            reverse("add_user"),
            {"username": "newbie", "password1": "Xy!9-long-pass", "password2": "Xy!9-long-pass"},
        )
        assert User.objects.filter(username="newbie", is_superuser=False).exists()

    def test_add_user_link_hidden_from_operator(self, operator_client):
        page = operator_client.get(reverse("dashboard")).content
        assert b"/add-user/" not in page


@pytest.mark.defect
@pytest.mark.xfail(reason="DEF-05: any logged-in user can add catalog products; README says master data is admin-only")
def test_operator_cannot_add_master_data_product(operator_client):
    operator_client.post(
        reverse("add_product"),
        {"sku": "OP-001", "name": "Unauthorised", "category": "x", "unit_cost": "1.00"},
    )
    assert not Product.objects.filter(sku="OP-001").exists()


# --------------------------------------------------------------------------
# JWT API authentication
# --------------------------------------------------------------------------
API_ROOT = "/api/inventory/"  # DRF router root; requires authentication


@pytest.fixture
def api():
    return APIClient()


class TestJwtAuth:
    def test_obtain_token_with_valid_credentials(self, api, operator_user):
        response = api.post(reverse("token_obtain_pair"),
                            {"username": "operator", "password": PASSWORD}, format="json")
        assert response.status_code == 200
        assert set(response.json()) == {"access", "refresh"}

    def test_obtain_token_with_wrong_password(self, api, operator_user):
        response = api.post(reverse("token_obtain_pair"),
                            {"username": "operator", "password": "nope"}, format="json")
        assert response.status_code == 401
        assert "access" not in response.json()

    def test_api_requires_authentication(self, api):
        assert api.get(API_ROOT).status_code == 401

    def test_valid_access_token_is_accepted(self, api, operator_user):
        token = AccessToken.for_user(operator_user)
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert api.get(API_ROOT).status_code == 200

    def test_expired_access_token_is_rejected(self, api, operator_user):
        token = AccessToken.for_user(operator_user)
        token.set_exp(lifetime=-timedelta(seconds=1))
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert api.get(API_ROOT).status_code == 401

    def test_tampered_token_is_rejected(self, api, operator_user):
        token = str(AccessToken.for_user(operator_user))
        tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tampered}")
        assert api.get(API_ROOT).status_code == 401

    def test_token_of_deactivated_user_is_rejected(self, api, operator_user):
        token = AccessToken.for_user(operator_user)
        operator_user.is_active = False
        operator_user.save()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert api.get(API_ROOT).status_code == 401

    def test_refresh_returns_new_access_token(self, api, operator_user):
        refresh = RefreshToken.for_user(operator_user)
        response = api.post(reverse("token_refresh"), {"refresh": str(refresh)}, format="json")
        assert response.status_code == 200
        assert "access" in response.json()

    def test_access_token_cannot_be_used_as_refresh_token(self, api, operator_user):
        access = AccessToken.for_user(operator_user)
        response = api.post(reverse("token_refresh"), {"refresh": str(access)}, format="json")
        assert response.status_code == 401

    @pytest.mark.defect
    @pytest.mark.xfail(reason="DEF-04: BLACKLIST_AFTER_ROTATION is on but the token_blacklist app "
                              "is not installed, so an old refresh token keeps working after rotation")
    def test_rotated_refresh_token_cannot_be_reused(self, api, operator_user):
        old_refresh = str(RefreshToken.for_user(operator_user))
        first = api.post(reverse("token_refresh"), {"refresh": old_refresh}, format="json")
        assert first.status_code == 200
        replay = api.post(reverse("token_refresh"), {"refresh": old_refresh}, format="json")
        assert replay.status_code == 401
