# Operations

## Billing scope

This release targets regular domestic Indian sales invoiced in INR. The billing service supports multiple seller GST registrations per company, one full invoice per confirmed order, line discounts, operator-supplied GST rates, ad valorem cess, intra-state CGST/SGST, applicable CGST/UTGST and inter-state IGST. It calculates monetary amounts using decimal arithmetic with line-level rounding to paise. The seller's state and entered place of supply drive the split. The invoice captures its policy result and source details permanently.

Configure the seller's B2B IRP requirement with the business's tax adviser. Staff use the authorized IRP to submit and independently verify a registration, then attach the IRN and signed QR. The billing service checks document identity, seller, buyer and total against the supplied QR payload. Cryptographic verification and submission occur outside the workspace. Tax-rate selection, place-of-supply determination and current applicability remain operator inputs. [GSTN e-invoicing overview](https://tutorial.gst.gov.in/downloads/news/e_invoice_overview.pdf)

Exports, SEZ supplies, reverse charge, composition billing, credit/debit notes, e-way bills, returns filing, recurring subscriptions and bank reconciliation require additional workflows before use in those scenarios. Payment entries record collections made through an external bank or payment provider. Machine telemetry, finite-capacity scheduling, preventive maintenance and automated inspection are additional MES integrations. Registered companies have separate records within each service database.

Indian tax arithmetic and fiscal-year logic live in `services/billing/india.py`. Invoice snapshots include market and currency. A future country integration needs its own tax and numbering policy, registration model and regional customer/product validation. Historic snapshots retain their original policy outputs.

## First launch and releases

* Run `python scripts/deploy.py` to generate initial credentials, build the image, migrate each service once and wait for healthy containers.
* Run `docker compose exec -T gateway python manage.py setup_link` to obtain the first administrator setup link. For a configured HTTPS site, append `--origin https://your-host.example`. Treat this one-hour link as a credential. Django checks password strength at setup.
* Use `docker compose ps` for health and `docker compose logs --since 10m gateway mes inventory` for request and error logs. The first page of each service shows its recent business activity through the overview.
* Run migrations before scaling replicas. Keep old API contracts available during rolling updates. For a single-host deployment, `docker compose up -d --scale inventory=2` adds an inventory worker container. All replicas use the same stock database and locking rules.
* The local HTTP option is intended for a workstation. For external access, terminate TLS at a trusted reverse proxy on the gateway host, forward the original Host, overwrite X-Forwarded-Proto and rate-limit `/register/`, `/login/` and `/control/login/`. Set `ALLOWED_HOSTS` to the deployed hostname plus `127.0.0.1` for health checks and `gateway` for private campaign authorization, `TRUST_TLS_PROXY=1` and `LOCAL_HTTP=0`. Keep the private service network and the gateway's host port inaccessible to untrusted clients. Use encrypted private transport for a multi-host deployment.
* Supply secrets through your deployment secret manager. When rotating database role passwords, update PostgreSQL and the matching service credential together. The initialization shell script runs only for a fresh PostgreSQL volume. Rotating a service-call credential requires updating both ends of that link.
* Validate the settings for your domain, TLS policy, access roles, tax process and recovery objectives before serving live customers. CI exercises PostgreSQL and HTTP workflows. Load, high-availability and disaster-recovery acceptance depend on the deployment environment.

## Backup and recovery

Registered company staff can open **Reports and backups** in their workspace to download an operational backup. The ZIP contains a consistent database snapshot from each enabled service, including audit records, custom inventory fields, invoice documents and fiscal counters. The manifest identifies the company UUID, included services, byte lengths and SHA-256 checksums. A failed service export cancels the download. Disabling a module retains its data. Enable it before downloading a backup that needs those records.

Each service takes its snapshot at the time recorded in its JSON Lines header. For a common recovery point, pause business writes and campaign dispatch and let outstanding operations finish before downloading. Store archives in protected storage. Gateway user accounts, access policy, platform support and secrets are covered by the deployment backup described below.

To recover operational records, use the matching application and migrations with the original company UUID and gateway identities. Keep the affected services and campaign workers offline for that company during recovery. Each service restore checks the manifest and refuses to overwrite existing company records. A failed service restore rolls back that service’s transaction. Restore every service listed in the manifest before resuming operations.

```powershell
# In a local recovery workspace, repeat for each service listed in manifest.json.
.\.venv\Scripts\python.exe scripts/workspace.py restore --service inventory --tenant <company-uuid> --archive C:\backups\company.zip
```

For PostgreSQL, mount the archive into the recovery container and run `python manage.py restore_company /path/to/company.zip --tenant <company-uuid>` in the corresponding service environment. Check restored stock, invoice totals, fiscal counters and queued campaign deliveries before reopening the company.

For a coordinated business snapshot, suspend incoming writes, drain in-flight requests, then back up the five databases and keep the matching migration version and credentials in secure storage. For continuous recovery use managed PostgreSQL backups and WAL archiving with a coordinated recovery point across databases. The Compose volume holds the data on one machine.

The following example writes a custom-format archive inside the database container and copies it without text conversion. Repeat for `crm`, `inventory`, `mes` and `billing`. Store backups outside the checkout with encryption, retention and access control.

```powershell
docker compose exec -T db pg_dump -U postgres -Fc -d gateway -f /tmp/gateway.dump
docker compose cp db:/tmp/gateway.dump C:/secure-backups/gateway.dump
```

Rehearse restoration in a fresh deployment. Initialize its empty databases and service roles, copy each archive into the database container and run `pg_restore --exit-on-error -U postgres -d DATABASE ARCHIVE` into each corresponding empty database. Start the matching application version, verify health, inspect invoice totals and stock balances, and exercise a posting before promoting the restored system.

After a dependency timeout, reopen the relevant record. Retry a pending production posting or shipment with its original reference. If an invoice creation timed out, search for the confirmed order number before retrying. For collections use the same payment reference on retry. Insufficient stock leaves the order pending until its allocated stock is available.

## CRM campaigns and customer access

**Email configuration.** Preview mode records simulated steps in the delivery log. Live campaigns use the SMTP relay configured through `MARKETING_SMTP_HOST`, `MARKETING_SMTP_PORT` (default 587), `MARKETING_SMTP_USER`, `MARKETING_SMTP_PASSWORD`, `MARKETING_SMTP_TLS` (STARTTLS, default 1), `MARKETING_FROM` and `MARKETING_ORIGIN` (the public HTTPS gateway origin used for unsubscribe links). Keep credentials in the deployment secret store. Apply configuration to both the CRM API and its `campaigns` worker. Both the Compose deployment and the local launcher start the worker.

An audience is a launch-time snapshot, deduplicated by email address. Each step's delay starts after enrollment or the preceding accepted step. Pause stops new claims and allows in-flight delivery to finish. The worker checks current consent and the enrolled address before sending each step. The unsubscribe form works without a login and suppresses marketing for the matching email address. Changing a contact's email resets its consent. SMTP acceptance is the delivery metric. Mailbox opens and clicks are outside its definition.

Check **Campaign deliveries** for queued steps or messages requiring review. An interrupted SMTP operation can leave provider acceptance uncertain. After checking provider logs using the delivery UUID in the Message-ID, a CRM writer can reconcile it as Accepted, Retry or Skip. The worker polls every ten seconds and moves interrupted sends to review after ten minutes. Inspect its logs with `docker compose logs campaigns`.

**Customer portal.** In the administration console, select the registered company and use **Add login** with **Customer portal only** selected. Copy the numeric ID from the company's login list into **Gateway customer user ID** on the appropriate CRM contact with an account. Customers sign in at `/login/` and land at `/portal/` when CRM is enabled. Company staff use `/support/` for issues requiring platform administration.

**Reporting.** The forecast weights open deal values by stage (Lead 10%, Qualified 50%, Proposal 80%) and groups them by target close month. Monthly sales use confirmed order values after discounts, before taxes. Retention divides accounts that bought in both adjacent calendar months by the previous month's buying accounts. The current month is month to date. Campaign ROI uses explicitly attributed confirmed bookings less the recorded campaign cost, divided by that cost. Empty denominators display a dash. These measures use sales bookings independently of invoices or cash collection. Historical orders are backfilled using the recorded confirmation event, with the creation timestamp as a fallback. Historical contact and campaign attribution stay unassigned until supported by an explicit record.
