# Supply Chain & Inventory Tracker System

[![tests](https://github.com/anugyajais/Supply-Chain-Inventory-Tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/anugyajais/Supply-Chain-Inventory-Tracker/actions/workflows/tests.yml)

A full-stack, multi-echelon Supply Chain Management (SCM) system built with Django. This application handles complex Master Data Management (MDM), transactional purchasing workflows, real-time inventory tracking, and immutable audit trails.

Designed to demonstrate enterprise-grade backend architecture, including database locks, atomic transactions, and Role-Based Access Control (RBAC).

## ✨ Key Features

- **Multi-Location Architecture:** Tracks inventory independently across Suppliers, Warehouses, and Retail Stores.
- **Atomic Transactions:** Uses `transaction.atomic()` to ensure that Purchase Order state changes and Inventory Level updates either succeed completely or roll back, preventing ghost inventory.
- **Real-Time Valuation Dashboard:** Calculates live total inventory value, active purchase orders, and triggers automatic "Low Stock Alerts" based on dynamic reorder points.
- **Role-Based Access Control (RBAC):** Superuser dashboard for Master Data provision and restricted operator access for transactional workflows.
- **Immutable Audit Trail:** Every stock change generates a permanent `StockMovement` record detailing the user, timestamp, and reference document.
- **Optimized Queries:** Utilizes Django's `select_related` and `prefetch_related` to prevent N+1 query problems on complex list views.

## 🧪 Testing

99 automated tests (pytest-django + Playwright) run in GitHub Actions against PostgreSQL on every push. They cover auth and JWT, role-based access, stock integrity, order workflows and browser end-to-end journeys. The suite found 8 defects (2 fixed so far), logged in [DEFECTS.md](DEFECTS.md). See [TESTING.md](TESTING.md) for details.

## 💻 Tech Stack

- **Backend:** Python, Django, Django ORM
- **Frontend:** HTML5, Bootstrap 5, Vanilla JavaScript, Django Templates
- **Database:** SQLite (Development) / PostgreSQL (Production-ready)
- **Architecture:** MVC (Model-View-Controller)

## 📸 System Previews


![Dashboard](https://raw.githubusercontent.com/anugyajais/Supply-Chain-Inventory-Tracker/main/images/dashboard.png) – Real-time metrics and low stock alerts  

![Order Management](https://raw.githubusercontent.com/anugyajais/Supply-Chain-Inventory-Tracker/main/images/orders.png) – Purchase order workflows with nested line items  

![Inventory Tracking](https://raw.githubusercontent.com/anugyajais/Supply-Chain-Inventory-Tracker/main/images/inventory.png) – Global inventory tracking with status indicators

## 🗄️ Core Database Schema Highlights

The system utilizes a 15+ table relational schema. Key models include:

**1. Network**
- `Location` (Suppliers, Warehouses, Stores)
- `ShippingRoute`

**2. Catalog**
- `Product`
- `ProductSupplier`

**3. Inventory**
- `InventoryLevel` (Tracks quantity on hand, reorder points)
- `StockMovement` (Audit log)

**4. Transactions**
- `PurchaseOrder`
- `PurchaseOrderItem`

## 🚀 Quick Start & Installation

### 1. Clone the Repository
```bash
git clone https://github.com/anugyajais/Supply-Chain-Inventory-Tracker
cd supply-chain-tracker
```
### 2. Set up the Virtual Environment
```bash
# Create the environment
python -m venv projectenv

# Activate on Windows:
.\projectenv\Scripts\activate

# Activate on Mac/Linux:
source projectenv/bin/activate
```
### 3. Install Dependencies
```bash
pip install -r requirements.txt
```
### 4. Run Migrations
```bash
cd backend
python manage.py makemigrations
python manage.py migrate
```
### 5. Create a Superuser
```bash
python manage.py createsuperuser
```
### 6. Start the Development Server
```bash
python manage.py runserver
```
### 📝 Next Steps
* Access the admin panel at `http://127.0.0.1:8000/admin/`
* Create master data (Locations, Products, Suppliers)
* Test purchase order workflows and inventory tracking
* Customize low stock thresholds and reorder points

**🔗 Repository:** https://github.com/anugyajais/Supply-Chain-Inventory-Tracker


