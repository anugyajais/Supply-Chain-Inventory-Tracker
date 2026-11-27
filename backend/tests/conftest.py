"""
Shared fixtures and test-data factories.

Every test gets a fresh, empty PostgreSQL test database (pytest-django
wraps each test in a transaction and rolls it back), so tests never
depend on each other or on data someone created by hand.
"""
from decimal import Decimal

import pytest
from django.contrib.auth.models import User

from inventory.models import InventoryLevel, Product
from network.models import Location
from orders.models import PurchaseOrder, PurchaseOrderItem

PASSWORD = "S3cure-Test-Pass!"


@pytest.fixture(autouse=True)
def _simple_static_storage(settings):
    # Production uses Whitenoise's manifest storage, which needs `collectstatic`.
    # Tests use plain storage so templates render without a build step.
    settings.STATICFILES_STORAGE = "django.contrib.staticfiles.storage.StaticFilesStorage"


# --------------------------------------------------------------------------
# Users: one per access level the app actually has today
# --------------------------------------------------------------------------
@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser("admin", "admin@test.local", PASSWORD)


@pytest.fixture
def operator_user(db):
    """A normal logged-in user (non-superuser)."""
    return User.objects.create_user("operator", "op@test.local", PASSWORD)


@pytest.fixture
def admin_client(client, admin_user):
    client.force_login(admin_user)
    return client


@pytest.fixture
def operator_client(client, operator_user):
    client.force_login(operator_user)
    return client


# --------------------------------------------------------------------------
# Factories: small functions that build valid objects with overridable fields
# --------------------------------------------------------------------------
@pytest.fixture
def make_location(db):
    counter = {"n": 0}

    def _make(location_type="warehouse", **overrides):
        counter["n"] += 1
        fields = {
            "name": f"{location_type.title()} {counter['n']}",
            "location_type": location_type,
            "address": "1 Test Street",
            "city": "Gurugram",
        }
        fields.update(overrides)
        return Location.objects.create(**fields)

    return _make


@pytest.fixture
def make_product(db):
    counter = {"n": 0}

    def _make(**overrides):
        counter["n"] += 1
        fields = {
            "sku": f"SKU-{counter['n']:03d}",
            "name": f"Widget {counter['n']}",
            "unit_cost": Decimal("10.00"),
        }
        fields.update(overrides)
        return Product.objects.create(**fields)

    return _make


@pytest.fixture
def supplier(make_location):
    return make_location("supplier")


@pytest.fixture
def warehouse(make_location):
    return make_location("warehouse")


@pytest.fixture
def store(make_location):
    return make_location("store")


@pytest.fixture
def product(make_product):
    return make_product()


@pytest.fixture
def make_po(db, supplier, warehouse, product):
    """Create a purchase order with one line item."""

    def _make(quantity=100, unit_cost=Decimal("10.00"), status="draft", user=None):
        po = PurchaseOrder.objects.create(
            supplier=supplier, destination=warehouse, status=status, created_by=user
        )
        PurchaseOrderItem.objects.create(
            purchase_order=po, product=product,
            ordered_quantity=quantity, unit_cost=unit_cost,
        )
        po.update_total()
        return po

    return _make


@pytest.fixture
def stock(db):
    """Set the on-hand quantity of a product at a location."""

    def _set(product, location, qty, **extra):
        level, _ = InventoryLevel.objects.update_or_create(
            product=product, location=location,
            defaults={"quantity_on_hand": qty, **extra},
        )
        return level

    return _set
