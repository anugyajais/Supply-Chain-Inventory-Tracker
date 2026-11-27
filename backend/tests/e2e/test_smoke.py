"""
Browser smoke tests for the top user journeys.

Run with:  pytest -m e2e
Debug with: pytest -m e2e --headed --slowmo 500
"""
import re
from decimal import Decimal

import pytest
from playwright.sync_api import expect

from inventory.models import InventoryLevel, Product
from network.models import Location

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def catalog(transactional_db):
    """Minimum master data needed to raise a purchase order."""
    def loc(name, kind):
        return Location.objects.create(name=name, location_type=kind,
                                       address="1 Test St", city="Gurugram")
    return {
        "supplier": loc("Acme Supplies", "supplier"),
        "warehouse": loc("Central Warehouse", "warehouse"),
        "product": Product.objects.create(sku="WID-001", name="Blue Widget",
                                          unit_cost=Decimal("12.50")),
    }


def test_login_lands_on_dashboard(page, login, e2e_operator):
    login("operator")
    expect(page).to_have_url(f"{page.base}/")
    expect(page.get_by_role("link", name="Dashboard")).to_be_visible()


def test_wrong_password_shows_error_and_stays_on_login(page, login, e2e_operator):
    login("operator", password="wrong")
    expect(page).to_have_url(re.compile(r"/login/"))
    expect(page.locator(".alert")).to_be_visible()


def test_protected_page_redirects_to_login(page, e2e_operator):
    page.goto(f"{page.base}/orders/")
    expect(page).to_have_url(re.compile(r"/login/\?next=/orders/"))


def test_admin_only_link_visibility(page, login, e2e_operator, e2e_admin):
    login("operator")
    expect(page.get_by_role("link", name="+ Add User")).to_have_count(0)

    page.get_by_role("button", name="Log Out").click()
    login("admin")
    expect(page.get_by_role("link", name="+ Add User")).to_be_visible()


def test_create_and_receive_purchase_order_updates_stock(page, login, e2e_operator, catalog):
    """Core journey: raise a PO in the UI, receive it, see stock in inventory."""
    login("operator")

    # 1. Raise the PO
    page.goto(f"{page.base}/orders/create-po/")
    page.locator('select[name="supplier"]').select_option(label="Acme Supplies")
    page.locator('select[name="destination"]').select_option(label="Central Warehouse")
    page.locator('select[name="product"]').select_option(label="Blue Widget (WID-001)")
    page.locator('input[name="quantity"]').fill("40")
    page.locator('input[name="unit_cost"]').fill("12.50")
    page.locator('form[action="/orders/create-po/"] button[type="submit"]').click()
    expect(page).to_have_url(f"{page.base}/")

    # 2. Receive it from the order list
    page.goto(f"{page.base}/orders/")
    page.get_by_role("button", name=re.compile("Receive")).first.click()
    expect(page.locator(".alert-success")).to_contain_text("Inventory has been updated")
    expect(page.get_by_role("button", name="Completed")).to_be_visible()

    # 3. Stock is visible in the UI and correct in the database
    page.goto(f"{page.base}/inventory/")
    row = page.locator("tr", has_text="Blue Widget")
    expect(row).to_contain_text("Central Warehouse")
    expect(row).to_contain_text("40")
    assert InventoryLevel.objects.get(product=catalog["product"]).quantity_on_hand == 40


def test_browser_blocks_zero_quantity(page, login, e2e_operator, catalog):
    """The HTML min=1 guard works in the browser (the server-side gap is DEF-07)."""
    login("operator")
    page.goto(f"{page.base}/orders/create-po/")
    page.locator('input[name="quantity"]').fill("0")
    page.locator('input[name="unit_cost"]').fill("1")
    page.locator('form[action="/orders/create-po/"] button[type="submit"]').click()
    expect(page).to_have_url(re.compile(r"/orders/create-po/"))
    assert page.locator('input[name="quantity"]').evaluate("el => el.validity.rangeUnderflow")
