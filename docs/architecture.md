# Architecture and research

A browser talks only to the Django gateway. The gateway authenticates the session, checks the user's service role and calls a private domain API. Each service loads only its own Django application, migrations and database credentials. Domain code lives under `services/`. The `suite/` package contains the HTTP contracts, validation, access control and audit infrastructure.

| Decision | Source and implementation |
| --- | --- |
| Sales lifecycle | Leads progress through qualification and proposal. Accepted quotes retain their line items as sales orders. The CRM service owns buyer, commercial and shipment records. [Microsoft sales process](https://learn.microsoft.com/en-us/dynamics365/sales/nurture-sales-from-lead-order-sales) |
| MES boundary | Work centers, routings, production execution, material usage and inspection belong to manufacturing operations. Sales demand crosses into MES through confirmed order references. The implementation assumes discrete manufacturing. [ISA-95 enterprise and control integration](https://www.isa.org/standards-and-publications/isa-standards/isa-95-standard) |
| Inventory structure | Each stock bucket identifies a product, location and optional lot or serial. Every movement updates the ledger and affected balances together. Product-specific descriptive values and storage metadata use PostgreSQL JSONB via Django JSONField. [ERPNext item model](https://docs.frappe.io/erpnext/item) · [Batch inventory](https://docs.frappe.io/erpnext/batch) |
| Domestic tax documents | Billing snapshots seller, buyer, addresses, place of supply, HSN, units, quantities, discounts and taxes. Invoice numbers are unique per GST registration and April–March financial year. [GSTN taxpayer welcome kit](https://tutorial.gst.gov.in/downloads/news/welcome_kit_for_new_taxpyers.pdf) |
| Registration evidence | A seller requiring B2B registration produces an invoice pending IRP. A billing operator verifies the authentic IRP response externally and attaches its IRN and signed QR token. The application checks matching document details and prints the supplied QR. [GSTN e-invoice overview](https://tutorial.gst.gov.in/downloads/news/e_invoice_overview.pdf) · [IRP printing guidance](https://einvoice6.gst.gov.in/content/e-invoice-printing-process-mandatory-fields-modes-of-irn-generation/) |
| Transactions and concurrency | PostgreSQL supports relational constraints, exact numerics and row locks. Inventory locks affected products in a consistent order. Billing serializes fiscal counters by registration and collection posting by invoice. [PostgreSQL explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html) · [Django transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/) |
| Gateway and runtime | Django 5.2 provides authentication, sessions, CSRF protection, password validation, forms and versioned migrations. Gunicorn serves the container processes, and WhiteNoise serves the gateway's collected assets. Browser modules use standard DOM APIs and share the gateway origin. [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) · [Gunicorn](https://pypi.org/project/gunicorn/) · [WhiteNoise](https://pypi.org/project/whitenoise/) |

## HTTP contracts

The gateway exposes domain APIs under `/api/{service}`. All domain routes are versioned internally under `/v1`. Browser writes require an authenticated session, the service's write role, a JSON object and an `X-CSRFToken` header. The schema endpoint supplies resource names, field metadata, relationships, list columns and available command definitions.

| Method and path under a domain | Result |
| --- | --- |
| GET /schema | Resource and action definitions |
| GET /summary | Service metric and recent audit events |
| GET /{resource}?q=term&page=1 | Searchable page of up to 40 records with total count |
| POST /{resource} | Validated creation, returning the record and HTTP 201 |
| GET /{resource}/{uuid} | Detail, related display labels, editability and available actions |
| POST /{resource}/{uuid} | Full form update with the last observed timestamp in `_updated` |
| POST /{resource}/{uuid}/{command} | Atomic state transition with command-specific fields |

Stale edits and conflicting writes return 409. Validation failures return 422. A dependency outage returns 503, and the overview can still display metrics from available domains. Each process has a database-backed `/healthz` endpoint.

The gateway has a distinct credential for each target. Domain-to-domain credentials authorize named operations only. MES can look up sales orders and catalog records and post production. CRM can look up catalog records and post shipments. Billing can load confirmed order snapshots. Service credentials and database passwords are separately generated. Each application container receives only the credentials required for its service links.

## Company identity and access

The gateway owns login sessions, the singleton owner, company membership and subadmin assignments. Company logins receive permissions from current company status and enabled modules. The gateway sends the authenticated company's ID and permissions with internal domain calls. Administrator logins use separate session and CSRF cookies. The gateway checks company assignments and delegated limits on administrative requests. Owner and subadmin sessions have no operational service grants. Platform support conversations and company access history live in the gateway database. Domain services scope records, audit events, relational choices and business identifiers to that company. Cross-service operations carry the same company ID and check access to the dependent module. For example, a registered company needs both CRM and inventory enabled to post a shipment.

The CRM campaign worker checks the gateway for company status and an enabled CRM subscription before processing due deliveries. It leaves deliveries queued while access is suspended or the policy endpoint is unavailable.

## Consistency and scaling

* Product locks serialize competing stock postings for the same SKU. A movement header, its lines and all balance changes commit or roll back together. A serial can have at most one positive unit across all locations.
* A work order's inspected quantities and allocations are durable before production is posted. Inventory uses the work order UUID as its idempotency key. If the inventory transaction commits and its reply is lost, retrying **Post production** acknowledges the original movement. Shipment posting uses the same pattern with a frozen dispatch allocation and sales order UUID.
* Invoice creation locks the seller's fiscal counter, takes a commercial snapshot and marks the sales order reference unique in billing. An invoice is issued for the complete order. Payment references are unique within an invoice. Repeating the same reference and amount preserves the balance. Conflicting amounts are rejected.
* The Compose deployment uses one PostgreSQL server to host five databases with different owners. Each service's database can move to its own PostgreSQL instance using its `DB_HOST` setting. Application replicas share only their own service database. The gateway uses DB-backed sessions.
* All integrations are synchronous HTTP with bounded waits. Inventory posting and settlement can be retried by their stable business keys. A posted ledger entry is corrected with a new compensating movement. The activity feed records authenticated operator actions.
