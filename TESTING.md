# Testing

99 automated tests: API and auth tests, permission tests, workflow and stock-integrity tests, and Playwright browser tests. They run on every push and pull request through GitHub Actions, against a real PostgreSQL 16 database.

## What is covered

| Suite | File | What it proves |
|---|---|---|
| Auth & access | `backend/tests/test_auth_and_access.py` | Session login/logout, invalid credentials, every protected page redirects anonymous users, admin-only pages reject operators (even with direct POSTs), JWT issue / expiry / tampering / refresh / rotation |
| Inventory engine | `backend/tests/test_inventory_engine.py` | Stock never goes negative (boundary at 0 and -1), failed updates leave no audit row, the audit trail replays to the on-hand figure, status boundaries (out of stock / low / ok / overstock), valuation maths in `Decimal` |
| Order workflows | `backend/tests/test_order_workflows.py` | PO state machine (allowed and rejected transitions), partial receipts, damaged goods, cancellation releasing incoming stock, stock conserved across transfers, PO numbering |
| Web pages | `backend/tests/test_web_views.py` | Create-PO form: happy path, bad input rolls back atomically, inactive suppliers hidden. Receive: idempotent on double-submit, GET is safe, 404s. Dashboard figures |
| Browser E2E | `backend/tests/e2e/test_smoke.py` | Login, wrong password, redirect to login, admin-only link visibility, full journey: create PO → receive → stock visible in inventory |

**Known defects:** the suite found 8 defects. Each one is documented in [DEFECTS.md](DEFECTS.md) and pinned by a strict `xfail` test while it is open, so CI flags it the moment a defect is fixed.

## Running locally

```bash
pip install -r requirements.txt
python -m playwright install chromium

# PostgreSQL must be running (see DB_* settings in backend/supply_chain/settings.py)
cd backend
pytest                    # everything
pytest -m "not e2e"       # fast: API, permission and workflow tests only
pytest -m e2e --headed    # watch the browser tests run
```

## Conventions

- **Isolated data:** each test gets an empty database and builds its own data with the factories in `tests/conftest.py` (`make_po`, `make_product`, `stock`, ...). No test depends on another test or on hand-entered data.
- **No retries:** flaky tests get fixed, not re-run. Browser tests use Playwright's auto-waiting `expect()` assertions, never `sleep()`.
- **Hermetic browser tests:** third-party CDN requests are blocked, so the tests don't depend on the internet.
- **Every bug gets a test:** a new defect is added to `DEFECTS.md` with a failing (`xfail`) test before it is fixed.
