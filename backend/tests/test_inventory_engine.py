"""
Inventory engine tests: stock math, atomic updates and the audit trail.

The rule under test: stock never goes negative, every change writes exactly
one StockMovement, and a failed change leaves no trace at all.
"""
from decimal import Decimal

import pytest
from django.db import IntegrityError

from inventory.models import InventoryLevel, StockMovement
from inventory.utils import adjust_inventory, get_inventory_value, update_inventory

pytestmark = pytest.mark.django_db

# Every real caller passes a source document; see DEF-01 for what happens without one.
REF = {"reference_type": "PurchaseOrderReceipt", "reference_id": 1}


class TestUpdateInventory:
    def test_addition_increases_stock_and_writes_audit_row(self, product, warehouse, operator_user):
        update_inventory(product, warehouse, 25, "purchase", user=operator_user, **REF)

        level = InventoryLevel.objects.get(product=product, location=warehouse)
        assert level.quantity_on_hand == 25
        movement = StockMovement.objects.get()
        assert (movement.quantity, movement.movement_type, movement.created_by) == (25, "purchase", operator_user)

    def test_deduction_is_recorded_as_negative_movement(self, product, warehouse, stock):
        stock(product, warehouse, 10)
        update_inventory(product, warehouse, -4, "sale", **REF)
        assert InventoryLevel.objects.get().quantity_on_hand == 6
        assert StockMovement.objects.get().quantity == -4

    def test_deducting_exactly_all_stock_is_allowed(self, product, warehouse, stock):
        stock(product, warehouse, 10)  # boundary: 10 - 10 = 0
        update_inventory(product, warehouse, -10, "sale", **REF)
        assert InventoryLevel.objects.get().quantity_on_hand == 0

    def test_overdraw_by_one_is_rejected_and_leaves_no_trace(self, product, warehouse, stock):
        stock(product, warehouse, 10)  # boundary: 10 - 11 = -1
        with pytest.raises(ValueError, match="Insufficient stock"):
            update_inventory(product, warehouse, -11, "sale", **REF)
        assert InventoryLevel.objects.get().quantity_on_hand == 10
        assert StockMovement.objects.count() == 0  # no ghost audit row

    def test_deduction_from_location_with_no_stock_record_is_rejected(self, product, warehouse):
        with pytest.raises(ValueError):
            update_inventory(product, warehouse, -1, "sale", **REF)
        assert StockMovement.objects.count() == 0

    def test_audit_rows_sum_to_current_stock(self, product, warehouse):
        """Replaying the audit trail must reproduce the on-hand figure."""
        for qty in (50, -20, 15, -45, 7):
            update_inventory(product, warehouse, qty, "adjustment", **REF)
        level = InventoryLevel.objects.get(product=product, location=warehouse)
        total_moved = sum(StockMovement.objects.values_list("quantity", flat=True))
        assert level.quantity_on_hand == total_moved == 7


@pytest.mark.defect
@pytest.mark.xfail(raises=IntegrityError,
                   reason="DEF-01: reference_type defaults to None but the column is NOT NULL")
def test_movement_without_source_document_is_saved(product, warehouse):
    update_inventory(product, warehouse, 5, "adjustment")
    assert StockMovement.objects.get().reference_type in ("", None)


class TestAdjustInventory:
    @pytest.mark.defect
    @pytest.mark.xfail(raises=IntegrityError,
                       reason="DEF-01: adjust_inventory never passes reference_type, so every "
                              "manual stock adjustment crashes")
    def test_adjustment_writes_only_the_difference(self, product, warehouse, stock, admin_user):
        stock(product, warehouse, 40)
        adjust_inventory(product, warehouse, new_quantity=37, user=admin_user, reason="cycle count")
        level = InventoryLevel.objects.get()
        assert level.quantity_on_hand == 37
        assert level.last_counted_at is not None
        assert StockMovement.objects.get().quantity == -3

    def test_adjustment_to_same_quantity_writes_no_movement(self, product, warehouse, stock, admin_user):
        stock(product, warehouse, 40)
        adjust_inventory(product, warehouse, new_quantity=40, user=admin_user)
        assert StockMovement.objects.count() == 0


class TestStockStatus:
    @pytest.mark.parametrize(
        "on_hand,expected",
        [
            (0, "out_of_stock"),
            (9, "low_stock"),   # one below reorder point
            (10, "ok"),         # exactly at reorder point is NOT low
            (100, "ok"),        # exactly at max stock
            (101, "overstock"), # one above max stock
        ],
    )
    def test_status_boundaries(self, product, warehouse, stock, on_hand, expected):
        level = stock(product, warehouse, on_hand, reorder_point=10, max_stock=100)
        assert level.get_status() == expected

    def test_available_quantity_never_negative(self, product, warehouse, stock):
        level = stock(product, warehouse, 5, quantity_reserved=8)
        assert level.quantity_available == 0


class TestInventoryValue:
    def test_value_is_quantity_times_unit_cost_across_locations(
        self, make_product, warehouse, make_location, stock
    ):
        a = make_product(unit_cost=Decimal("12.50"))
        b = make_product(unit_cost=Decimal("0.99"))
        stock(a, warehouse, 4)                      # 50.00
        stock(b, make_location("warehouse"), 100)   # 99.00
        assert get_inventory_value() == Decimal("149.00")

    def test_value_for_single_location(self, product, warehouse, make_location, stock):
        stock(product, warehouse, 3)
        stock(product, make_location("warehouse"), 1000)
        assert get_inventory_value(location=warehouse) == Decimal("30.00")
