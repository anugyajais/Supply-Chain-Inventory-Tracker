"""
Order workflow tests: purchase orders, transfers and sales.

Each workflow is a state machine (draft -> confirmed -> shipped -> received).
Tests check the allowed moves, the rejected moves, and that stock and
"incoming" quantities stay consistent at every step.
"""
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from inventory.models import DemandHistory, InventoryLevel, StockMovement
from orders.models import (
    PurchaseOrder, SalesOrder, SalesOrderItem, TransferOrder, TransferOrderItem,
)
from orders.workflows import (
    approve_transfer_order, cancel_purchase_order, confirm_purchase_order,
    fulfill_sales_order, receive_purchase_order, receive_transfer_order,
    ship_transfer_order,
)

pytestmark = pytest.mark.django_db


def receipt(po, qty, condition="good"):
    item = po.items.get()
    return {"received_at": timezone.now(),
            "items": [{"purchase_order_item_id": item.id, "quantity_received": qty,
                       "condition": condition}]}


def level(product, location):
    return InventoryLevel.objects.get(product=product, location=location)


# --------------------------------------------------------------------------
# Purchase orders
# --------------------------------------------------------------------------
class TestPurchaseOrderNumbering:
    def test_po_numbers_are_sequential_per_year(self, make_po):
        year = timezone.now().year
        assert [make_po().po_number for _ in range(3)] == [
            f"PO-{year}-0001", f"PO-{year}-0002", f"PO-{year}-0003"]

    def test_total_is_quantity_times_unit_cost(self, make_po):
        po = make_po(quantity=3, unit_cost=Decimal("33.33"))
        assert po.total_amount == Decimal("99.99")  # no float rounding drift

    @pytest.mark.defect
    @pytest.mark.xfail(reason="DEF-06: numbering sorts as text, so after PO-YYYY-9999 "
                              "the next two POs both get PO-YYYY-10000")
    def test_numbering_survives_past_9999(self, make_po):
        first = make_po()
        PurchaseOrder.objects.filter(pk=first.pk).update(
            po_number=f"PO-{timezone.now().year}-9999")
        make_po()           # becomes ...-10000
        make_po()           # must become ...-10001, not crash


class TestPurchaseOrderWorkflow:
    def test_confirm_moves_quantity_to_incoming(self, make_po, product, warehouse, admin_user):
        po = make_po(quantity=100)
        confirm_purchase_order(po, admin_user)
        assert po.status == "confirmed"
        assert level(product, warehouse).quantity_incoming == 100
        assert level(product, warehouse).quantity_on_hand == 0

    def test_full_receipt_moves_incoming_to_on_hand(self, make_po, product, warehouse):
        po = make_po(quantity=100)
        confirm_purchase_order(po)
        receive_purchase_order(po, receipt(po, 100))
        po.refresh_from_db()
        inv = level(product, warehouse)
        assert po.status == "received"
        assert (inv.quantity_on_hand, inv.quantity_incoming) == (100, 0)
        assert StockMovement.objects.get().quantity == 100

    def test_partial_receipt_keeps_po_open(self, make_po, product, warehouse):
        po = make_po(quantity=100)
        confirm_purchase_order(po)
        receive_purchase_order(po, receipt(po, 60))
        po.refresh_from_db()
        inv = level(product, warehouse)
        assert po.status == "shipped"
        assert po.items.get().status == "partial"
        assert (inv.quantity_on_hand, inv.quantity_incoming) == (60, 40)

    def test_damaged_goods_are_not_added_to_stock(self, make_po, product, warehouse):
        po = make_po(quantity=10)
        confirm_purchase_order(po)
        receive_purchase_order(po, receipt(po, 10, condition="damaged"))
        assert level(product, warehouse).quantity_on_hand == 0
        assert StockMovement.objects.count() == 0

    @pytest.mark.parametrize("status", ["confirmed", "received", "cancelled"])
    def test_only_draft_po_can_be_confirmed(self, make_po, status):
        with pytest.raises(ValidationError):
            confirm_purchase_order(make_po(status=status))

    def test_draft_po_cannot_be_received(self, make_po):
        po = make_po()
        with pytest.raises(ValidationError):
            receive_purchase_order(po, receipt(po, 1))

    def test_cancelling_confirmed_po_releases_incoming(self, make_po, product, warehouse):
        po = make_po(quantity=100)
        confirm_purchase_order(po)
        receive_purchase_order(po, receipt(po, 30))
        cancel_purchase_order(po, reason="supplier delay")
        inv = level(product, warehouse)
        assert po.status == "cancelled"
        assert (inv.quantity_on_hand, inv.quantity_incoming) == (30, 0)  # received stock stays

    @pytest.mark.parametrize("status", ["received", "closed", "cancelled"])
    def test_finished_po_cannot_be_cancelled(self, make_po, status):
        with pytest.raises(ValidationError):
            cancel_purchase_order(make_po(status=status))

    @pytest.mark.defect
    @pytest.mark.xfail(reason="DEF-03: receiving more than ordered is accepted and inflates stock")
    def test_over_receipt_is_rejected(self, make_po, product, warehouse):
        po = make_po(quantity=100)
        confirm_purchase_order(po)
        with pytest.raises(ValidationError):
            receive_purchase_order(po, receipt(po, 150))


# --------------------------------------------------------------------------
# Transfers between locations
# --------------------------------------------------------------------------
@pytest.fixture
def transfer(db, product, warehouse, store, stock):
    stock(product, warehouse, 50)
    order = TransferOrder.objects.create(from_location=warehouse, to_location=store)
    TransferOrderItem.objects.create(transfer_order=order, product=product, requested_quantity=20)
    return order


class TestTransferWorkflow:
    def test_transfer_conserves_total_stock(self, transfer, product, warehouse, store):
        approve_transfer_order(transfer)
        ship_transfer_order(transfer)
        # In transit: gone from source, expected at destination
        assert level(product, warehouse).quantity_on_hand == 30
        assert level(product, store).quantity_incoming == 20

        receive_transfer_order(transfer)
        src, dst = level(product, warehouse), level(product, store)
        assert (src.quantity_on_hand, dst.quantity_on_hand, dst.quantity_incoming) == (30, 20, 0)
        assert src.quantity_on_hand + dst.quantity_on_hand == 50  # nothing created or lost
        assert transfer.status == "completed"
        assert sorted(StockMovement.objects.values_list("quantity", flat=True)) == [-20, 20]

    def test_approval_blocked_when_reserved_stock_leaves_too_little(
        self, transfer, product, warehouse
    ):
        InventoryLevel.objects.filter(product=product, location=warehouse).update(quantity_reserved=31)
        with pytest.raises(ValidationError, match="Insufficient stock"):
            approve_transfer_order(transfer)  # 50 on hand - 31 reserved = 19 < 20

    def test_cannot_ship_unapproved_transfer(self, transfer):
        with pytest.raises(ValidationError):
            ship_transfer_order(transfer)

    def test_cannot_receive_transfer_twice(self, transfer, product, store):
        approve_transfer_order(transfer)
        ship_transfer_order(transfer)
        receive_transfer_order(transfer)
        with pytest.raises(ValidationError):
            receive_transfer_order(transfer)
        assert level(product, store).quantity_on_hand == 20


# --------------------------------------------------------------------------
# Sales
# --------------------------------------------------------------------------
# Regression test for DEF-02 (fixed)
def test_sale_deducts_stock(product, store, stock):
    stock(product, store, 10)
    order = SalesOrder.objects.create(store=store)
    SalesOrderItem.objects.create(sales_order=order, product=product,
                                  quantity_ordered=4, unit_price=Decimal("15.00"))
    result = fulfill_sales_order(order)
    assert result["fully_fulfilled"] is True
    assert level(product, store).quantity_on_hand == 6


def test_two_sales_on_one_day_add_up_in_demand_history(product, store, stock):
    stock(product, store, 10)
    for qty in (4, 3):
        order = SalesOrder.objects.create(store=store)
        SalesOrderItem.objects.create(sales_order=order, product=product,
                                      quantity_ordered=qty, unit_price=Decimal("15.00"))
        fulfill_sales_order(order)
    assert DemandHistory.objects.get().quantity_sold == 7
    assert level(product, store).quantity_on_hand == 3
