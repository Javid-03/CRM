# Foundry CRM and manufacturing workspace

Foundry connects customer sales, shop-floor execution, stock control and Indian billing in one browser workspace. Five HTTP services run as independent processes with five separately owned databases. The deployment target is a single operating company with multiple users, storage sites, work centers and seller GST registrations.

## Run with Docker

Requires Docker Compose v2, a running Docker engine and Python 3.11 or newer on the host. The deployment script uses the Python standard library.

```powershell
# For a loopback-only workstation deployment
$env:LOCAL_HTTP = "1"
python scripts/deploy.py
docker compose exec -T gateway python manage.py setup_link
```

Open the printed setup link on this computer and choose the first administrator's username and password. The link expires after one hour and setup closes once a user exists. Generate a fresh link with the same command if necessary. Subsequent sign-ins use [the workspace](http://127.0.0.1:8100).

The deployment script generates random credentials in the ignored `.env`, builds the application image, prepares role-isolated PostgreSQL databases, applies migrations and waits for health checks. It preserves existing data when rerun. Only the gateway port is published, bound to loopback. Keep `.env` private, especially when the checkout resides in a synced folder.

In **Manage access → Users**, create operators and assign service groups such as `crm.write`, `mes.write` or `billing.read`. A write group includes read access. Ordinary operators use the workspace directly. The administrator manages identities and group memberships.

## What each service owns

| Service | Operator workflows |
| --- | --- |
| Gateway | Sign-in, first-owner setup, access management, cross-service dashboard, activity feed and same-origin API routing |
| CRM | Prospect and customer profiles, preferences, purchase and interaction history, deal stages, forecasts, follow-ups, quotes, shipments, segmented email campaigns, customer support portal, feedback and sales reporting |
| Inventory | Custom product schemas, SKU catalog, nested storage locations, category restrictions, receipts, transfers, issues, lot and serial tracking, balances and immutable movement history |
| Manufacturing | Work centers, revisioned bills of materials, ordered routing steps, scheduled work orders, material allocations, downtime, inspection, accepted output, scrap and production posting |
| Billing | Seller registrations, INR invoices from confirmed orders, financial-year numbering, domestic GST calculations, printable invoices, verified IRP response entry, partial payments and receivables |

## Walk through a sale

1. In **Inventory → Product categories**, define a category such as *Castings*. Add fields such as alloy grade (choice), weight (number) and inspected (boolean). **Products** builds the appropriate inputs for that category.
2. Create the component and finished SKUs with base units, HSN codes and tracking policies. Create storage locations with your own types, parent locations, environmental properties and optional category restrictions. In **Stock movements**, receive material by supplying a destination code and leaving the source empty.
3. In **Sales CRM**, create an account, contact and opportunity. Record calls or meetings and advance the deal. Create a quotation with catalog SKUs, quantities, prices, discounts and applicable tax rates. **Confirm order** freezes its commercial lines and buyer details.
4. In **Manufacturing**, create a work center and a BOM revision with component quantities per finished unit. Add routing steps in execution order. Schedule a work order against the confirmed sale and allocate components by location and lot. Start the run, complete its operations, record inspection results and post production. Posting consumes the allocated components and receives accepted output in one inventory transaction.
5. Open the sales order, allocate its shipment by SKU, location and lot, then post shipment. The movement history retains the sales order's stable integration reference.
6. In **Billing**, configure the seller's GST registration and applicable B2B IRP requirement. Create an invoice from the confirmed order and enter its place of supply and payment due date. Record collections against external payment references and print the invoice from its detail page.

Category fields support text, number, date, boolean and choice values. Compatible category edits apply to existing products. To introduce a required field into a populated category, add it as optional, fill each product, then mark it required. Location restrictions apply through the parent hierarchy. Store a lot across multiple bins or track a serialized unit through transfers. Quantities use up to three decimal places in the product's base unit.

## CRM workflows

* Open **Sales CRM → Contacts** to capture a prospect before assigning an account. Record calls, chats and tasks against the contact. Link an account when the prospect enters a deal. Contact detail brings together their linked deals, purchases, interactions, tickets and campaign messages. Account detail includes orders recorded before individual contact attribution was available.
* Use **Audience segments** to filter opted-in contacts by lifecycle, interest and state. **Campaigns** accepts an ordered sequence of email subjects, bodies and day delays. Launch captures the matching audience and schedules the first step. The worker advances recipients after each accepted message. Preview mode exercises the sequence locally. **Campaign deliveries** shows each recipient's status, scheduled date and message.
* Link a customer login to its contact to enable the [support portal](http://127.0.0.1:8100/portal/). Customers can open tickets, read replies, continue a conversation and rate a resolution. Operators use **Support cases → Log customer-visible reply** to share a response or record a call or chat.
* Open **Reports** for stage performance, weighted forecast by target close month, order trends, repeat-customer retention and attributed campaign ROI. Select a launched campaign on a quote to credit its bookings when the order is confirmed.

Configuration, metric definitions and delivery recovery are in [Operations](docs/operations.md#crm-campaigns-and-customer-access).

## Local development

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/workspace.py migrate
.\.venv\Scripts\python.exe scripts/workspace.py admin
.\.venv\Scripts\python.exe scripts/workspace.py run
```

Local development uses five SQLite files under `.state` and ports 8100–8104. Stop the Docker gateway first if it is already using port 8100. On Linux or macOS use `.venv/bin/python`. Docker and local development have separate users and data.

## Verification

```powershell
.\.venv\Scripts\python.exe scripts/workspace.py check
.\.venv\Scripts\python.exe tests/test_workflow.py
python scripts/test_postgres.py
```

The first workflow test command launches isolated services with disposable SQLite databases. The PostgreSQL suite creates and cleans up a uniquely named Compose project. Both exercise real HTTP, sign-in, access controls, sales conversion, stock rollback, routed production, shipment, tax and concurrent payment retries. To run the optional browser scenario, install Playwright in the development environment and set `CHROME_BIN` to an installed Chrome executable before running the SQLite suite.

## Deployment and design references

Service contracts, research sources and consistency rules are in [Architecture and research](docs/architecture.md). Billing coverage, first deployment, backups, recovery and service scaling are in [Operations](docs/operations.md).
