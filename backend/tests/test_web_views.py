"""
Tests for the web pages users actually click: create PO, receive PO, dashboard.

These go through Django's test client (real URL routing, middleware, CSRF-exempt
test client, templates), so they catch bugs the workflow-level tests can't.
"""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models import InventoryLevel, StockMovement
from orders.models import PurchaseOrder, PurchaseOrderItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def po_form(supplier, warehouse, product):
    def _form(**overrides):
        data = {"supplier": supplier.id, "destination": warehouse.id,
                "product": product.id, "quantity": "100", "unit_cost": "12.50"}
        data.update(overrides)
        return data
    return _form


class TestCreatePurchaseOrderPage:
    def test_valid_form_creates_draft_po_with_line_item(self, operator_client, operator_user, po_form):
        response = operator_client.post(reverse("create_po"), po_form())
        assert response.status_code == 302
        po = PurchaseOrder.objects.get()
        assert (po.status, po.created_by) == ("draft", operator_user)
        assert po.total_amount == Decimal("1250.00")
        assert po.items.get().ordered_quantity == 100

    def test_form_only_offers_active_suppliers(self, operator_client, make_location):
        make_location("supplier", name="Active Supplier Co")
        make_location("supplier", name="Retired Supplier Co", is_active=False)
        page = operator_client.get(reverse("create_po")).content.decode()
        assert "Active Supplier Co" in page
        assert "Retired Supplier Co" not in page

    @pytest.mark.parametrize("field,bad_value", [
        ("quantity", "abc"),
        ("quantity", ""),
        ("unit_cost", "ten"),
        ("supplier", "999999"),   # supplier that doesn't exist
        ("product", "999999"),
    ])
    def test_bad_input_shows_error_and_saves_nothing(self, operator_client, po_form, field, bad_value):
        response = operator_client.post(reverse("create_po"), po_form(**{field: bad_value}))
        assert response.status_code == 200
        assert b"Error" in response.content
        # Atomic transaction: no half-created PO or orphan line item
        assert PurchaseOrder.objects.count() == 0
        assert PurchaseOrderItem.objects.count() == 0

    @pytest.mark.defect
    @pytest.mark.xfail(reason="DEF-07: server accepts zero/negative quantity; only the browser's "
                              "min=1 attribute blocks it")
    @pytest.mark.parametrize("quantity", ["0", "-50"])
    def test_non_positive_quantity_is_rejected(self, operator_client, po_form, quantity):
        operator_client.post(reverse("create_po"), po_form(quantity=quantity))
        assert PurchaseOrder.objects.count() == 0


class TestReceivePurchaseOrderPage:
    def test_receive_adds_stock_at_destination(self, operator_client, make_po, product, warehouse):
        po = make_po(quantity=40)
        response = operator_client.post(reverse("receive_po", args=[po.id]))
        assert response.status_code == 302
        po.refresh_from_db()
        assert po.status == "received"
        assert InventoryLevel.objects.get(product=product, location=warehouse).quantity_on_hand == 40

    def test_receiving_twice_does_not_double_count(self, operator_client, make_po, product, warehouse):
        po = make_po(quantity=40)
        url = reverse("receive_po", args=[po.id])
        operator_client.post(url)
        operator_client.post(url)  # double-click / replayed request
        assert InventoryLevel.objects.get(product=product, location=warehouse).quantity_on_hand == 40

    def test_get_request_does_not_change_stock(self, operator_client, make_po):
        po = make_po(quantity=40)
        operator_client.get(reverse("receive_po", args=[po.id]))
        po.refresh_from_db()
        assert po.status == "draft"
        assert InventoryLevel.objects.count() == 0

    def test_unknown_po_returns_404(self, operator_client):
        assert operator_client.post(reverse("receive_po", args=[424242])).status_code == 404

    def test_anonymous_user_cannot_receive(self, client, make_po):
        po = make_po(quantity=40)
        client.post(reverse("receive_po", args=[po.id]))
        po.refresh_from_db()
        assert po.status == "draft"

    # Regression test for DEF-08 (fixed)
    def test_receive_writes_audit_trail(self, operator_client, make_po):
        po = make_po(quantity=40)
        operator_client.post(reverse("receive_po", args=[po.id]))
        movement = StockMovement.objects.get()
        assert movement.quantity == 40
        assert movement.movement_type == "purchase"

    def test_cancelled_po_cannot_be_received(self, operator_client, make_po):
        po = make_po(quantity=40, status="cancelled")
        operator_client.post(reverse("receive_po", args=[po.id]))
        po.refresh_from_db()
        assert po.status == "cancelled"
        assert StockMovement.objects.count() == 0

    def test_audit_trail_is_read_only_in_admin(self, admin_client, operator_client, make_po, admin_user):
        operator_client.post(reverse("receive_po", args=[make_po(quantity=40).id]))
        movement = StockMovement.objects.get()
        admin_client.force_login(admin_user)
        for action in ("change", "delete"):
            url = reverse(f"admin:inventory_stockmovement_{action}", args=[movement.id])
            assert admin_client.post(url, {"post": "yes"}).status_code == 403
        assert StockMovement.objects.count() == 1


class TestDashboard:
    def test_empty_dashboard_renders(self, operator_client):
        response = operator_client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert response.context["total_value"] == 0

    def test_dashboard_with_stock_shows_value_and_low_stock(
        self, operator_client, make_product, warehouse, stock
    ):
        low = make_product(unit_cost=Decimal("2.00"))
        fine = make_product(unit_cost=Decimal("1.00"))
        stock(low, warehouse, 3, reorder_point=10)
        stock(fine, warehouse, 50, reorder_point=10)
        response = operator_client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert response.context["total_value"] == Decimal("56.00")
        assert response.context["low_stock_count"] == 1

    def test_received_and_cancelled_pos_are_not_active(self, operator_client, make_po):
        for status in ("draft", "confirmed", "received", "cancelled", "closed"):
            make_po(status=status)
        assert operator_client.get(reverse("dashboard")).context["active_orders"] == 2
