# Defect Log

Defects found by the automated test suite. Each open defect has a test marked
`@pytest.mark.xfail(strict=True)` that reproduces it. Once a defect is fixed,
that test starts passing, `strict=True` makes CI fail, and you remove the marker.
The test then stays in the suite as a regression test.

| ID | Status | Severity | Area | Summary | Test |
|----|--------|----------|------|---------|------|
| DEF-01 | Open | High | Inventory | Manual stock adjustments always crash (NOT NULL violation) | `test_inventory_engine.py::test_movement_without_source_document_is_saved`, `TestAdjustInventory::test_adjustment_writes_only_the_difference` |
| DEF-02 | **Fixed** | Critical | Sales | Every sales order fulfilment crashes with `NameError` | `test_order_workflows.py::test_sale_deducts_stock` |
| DEF-03 | Open | High | Purchasing | Receiving more than was ordered is accepted and inflates stock | `test_order_workflows.py::TestPurchaseOrderWorkflow::test_over_receipt_is_rejected` |
| DEF-04 | Open | High | Security / Auth | An old JWT refresh token can still be used after it has been rotated | `test_auth_and_access.py::TestJwtAuth::test_rotated_refresh_token_cannot_be_reused` |
| DEF-05 | Open | Medium | Access control | Any logged-in user can add catalog products (master data) | `test_auth_and_access.py::test_operator_cannot_add_master_data_product` |
| DEF-06 | Open | Low | Purchasing | The PO after PO-YYYY-10000 collides with it (duplicate key error) | `test_order_workflows.py::TestPurchaseOrderNumbering::test_numbering_survives_past_9999` |
| DEF-07 | Open | Medium | Purchasing | Server accepts POs with zero or negative quantity | `test_web_views.py::TestCreatePurchaseOrderPage::test_non_positive_quantity_is_rejected` |
| DEF-08 | **Fixed** | High | Audit trail | The "Receive" button updates stock without writing a StockMovement | `test_web_views.py::TestReceivePurchaseOrderPage::test_receive_writes_audit_trail` |

---

### DEF-01: Manual stock adjustments always crash
**Repro:** Call `adjust_inventory(product, location, new_quantity=37, user=u)` on a level holding 40.
**Expected:** On-hand becomes 37 and one StockMovement of -3 is written.
**Actual:** `IntegrityError: null value in column "reference_type" violates not-null constraint`.
**Cause:** `update_inventory()` defaults `reference_type=None`, but `StockMovement.reference_type` is a `CharField(blank=True)`, which is NOT NULL in the database. `adjust_inventory()` never passes a reference.
**Suggested fix:** Default `reference_type=''` in `update_inventory`.

### DEF-02: Sales order fulfilment always crashes
**Repro:** Create a SalesOrder with one item for a store that has stock, then call `fulfill_sales_order(order)`.
**Expected:** Stock is deducted and the order is marked `fulfilled`.
**Actual:** `NameError: name 'models' is not defined` on the `DemandHistory.update_or_create(... models.F(...))` line. The transaction rolls back, so no sale can ever complete.
**Suggested fix:** Add `from django.db import models` (or `from django.db.models import F`). After that, re-run the test: using an `F()` expression in `defaults` on the *create* path of `update_or_create` may need a separate fix.
**Fix:** `fulfill_sales_order` now makes sure today's `DemandHistory` row exists, then adds to it with an `F()` update. `F()` cannot be used in `defaults` when the row is being created, so importing it alone was not enough.

### DEF-03: Over-receipt is accepted
**Repro:** Confirm a PO for 100 units, then receive 150 in good condition.
**Expected:** `ValidationError`. You cannot receive more than you ordered.
**Actual:** 150 units are added to stock. `PurchaseOrderItem.clean()` has the right rule, but `save()` never calls it, and the line-item status is not updated for this case.
**Suggested fix:** Validate `received_quantity + qty_received <= ordered_quantity` inside `receive_purchase_order`.

### DEF-04: Rotated refresh tokens can be replayed
**Repro:** POST a refresh token to `/api/token/refresh/` (you get a new pair), then POST the *same old* refresh token again.
**Expected:** 401. A stolen old token should be useless once it has been rotated.
**Actual:** 200, and the old token keeps issuing new access tokens.
**Cause:** `SIMPLE_JWT` sets `BLACKLIST_AFTER_ROTATION = True`, but `rest_framework_simplejwt.token_blacklist` is not in `INSTALLED_APPS`, so nothing is blacklisted.
**Suggested fix:** Add the app to `INSTALLED_APPS` and run `migrate`.

### DEF-05: Non-admin users can create master data
**Repro:** Log in as a normal user and POST a new product to `/products/add/`.
**Expected:** Refused. The README says master data is set up by the superuser.
**Actual:** The product is created.
**Note:** None of the role matrix in `DOCS/Project_design/user_roles.md` (Supplier / Warehouse Manager / Store Manager) is implemented yet. The only roles are superuser and logged-in user.

### DEF-06: PO numbering breaks past 9999
**Repro:** Make the latest PO `PO-2026-9999`, then create two more.
**Expected:** `PO-2026-10000`, then `PO-2026-10001`.
**Actual:** The second create fails with a duplicate key error. Ordering by `po_number` is a text sort, so `...-9999` still sorts last.
**Note:** The same pattern exists in `TransferOrder` and `SalesOrder` numbering.

### DEF-07: Zero or negative quantities accepted by the server
**Repro:** POST `/orders/create-po/` with `quantity=-50`.
**Expected:** A validation error, and no PO is created.
**Actual:** The PO is saved. Only the browser's `min="1"` attribute guards this, and anyone can bypass it with a direct request.
**Suggested fix:** Validate input in the view (or use a Django Form) and call `full_clean()` before saving.

### DEF-08: UI receipt bypasses the audit trail
**Repro:** Click **Receive** on a draft PO in `/orders/`.
**Expected:** Stock increases and a `StockMovement` (type `purchase`) is written, as the README promises for every stock change.
**Actual:** Stock increases but no StockMovement is created. The view also runs outside `transaction.atomic()`, so a failure partway through could leave the status and stock out of sync.
**Suggested fix:** Route the view through `update_inventory()` inside `transaction.atomic()`, or reuse the `receive_purchase_order` workflow.
**Fix:** `receive_po` now runs `confirm_purchase_order` and `receive_purchase_order` inside `transaction.atomic()` with the order row locked. Stock Movements are also read-only in the admin.
