# Operations

## Billing scope

This release targets regular domestic Indian sales invoiced in INR. The billing service supports multiple seller GST registrations for one company, one full invoice per confirmed order, line discounts, operator-supplied GST rates, ad valorem cess, intra-state CGST/SGST, applicable CGST/UTGST and inter-state IGST. It calculates monetary amounts using decimal arithmetic with line-level rounding to paise. The seller's state and entered place of supply drive the split. The invoice captures its policy result and source details permanently.

Configure the seller's B2B IRP requirement with the business's tax adviser. Staff use the authorized IRP to submit and independently verify a registration, then attach the IRN and signed QR. Foundry checks document identity, seller, buyer and total against the supplied QR payload. Cryptographic verification and submission occur outside Foundry. Tax-rate selection, place-of-supply determination and current applicability remain operator inputs. [GSTN e-invoicing overview](https://tutorial.gst.gov.in/downloads/news/e_invoice_overview.pdf)

Exports, SEZ supplies, reverse charge, composition billing, credit/debit notes, e-way bills, returns filing, recurring subscriptions and bank reconciliation require additional workflows before use in those scenarios. Payment entries record collections made through an external bank or payment provider. Machine telemetry, finite-capacity scheduling, preventive maintenance and automated inspection are additional MES integrations. Each company deployment has its own data and identity boundary.

Indian tax arithmetic and fiscal-year logic live in `services/billing/india.py`. Invoice snapshots include market and currency. A future country integration needs its own tax and numbering policy, registration model and regional customer/product validation. Historic snapshots retain their original policy outputs.

## First launch and releases

* Run `python scripts/deploy.py` to generate initial credentials, build the image, migrate each service once and wait for healthy containers.
* Run `docker compose exec -T gateway python manage.py setup_link` to obtain the first administrator setup link. For a configured HTTPS site, append `--origin https://your-host.example`. Treat this one-hour link as a credential. Django checks password strength at setup.
* Use `docker compose ps` for health and `docker compose logs --since 10m gateway mes inventory` for request and error logs. The first page of each service shows its recent business activity through the overview.
* Run migrations before scaling replicas. Keep old API contracts available during rolling updates. For a single-host deployment, `docker compose up -d --scale inventory=2` adds an inventory worker container. All replicas use the same stock database and locking rules.
* The local HTTP option is intended for a workstation. For external access, terminate TLS at a trusted reverse proxy on the gateway host, forward the original Host, overwrite X-Forwarded-Proto and rate-limit the login and admin login paths. Set `ALLOWED_HOSTS` to the deployed hostname plus `127.0.0.1` for health checks, `TRUST_TLS_PROXY=1` and `LOCAL_HTTP=0`. Keep the private service network and the gateway's host port inaccessible to untrusted clients. Use encrypted private transport for a multi-host deployment.
* Supply secrets through your deployment secret manager. When rotating database role passwords, update PostgreSQL and the matching service credential together. The initialization shell script runs only for a fresh PostgreSQL volume. Rotating a service-call credential requires updating both ends of that link.
* Validate the settings for your domain, TLS policy, access roles, tax process and recovery objectives before serving live customers. CI exercises PostgreSQL and HTTP workflows. Load, high-availability and disaster-recovery acceptance depend on the deployment environment.

## Backup and recovery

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

**Customer portal.** Create an ordinary gateway user with no operator groups in **Manage access → Users**. Copy the numeric user ID from its admin edit URL into **Gateway customer user ID** on the appropriate CRM contact with an account. On sign-in, this user lands at `/portal/`. Tickets and feedback are scoped to that contact. Staff reply text, call logs and chat logs entered through the customer-visible reply action appear in that ticket. The portal exchanges threaded messages with staff.

**Reporting.** The forecast weights open deal values by stage (Lead 10%, Qualified 50%, Proposal 80%) and groups them by target close month. Monthly sales use confirmed order values after discounts, before taxes. Retention divides accounts that bought in both adjacent calendar months by the previous month's buying accounts. The current month is month to date. Campaign ROI uses explicitly attributed confirmed bookings less the recorded campaign cost, divided by that cost. Empty denominators display a dash. These measures use sales bookings independently of invoices or cash collection. Historical orders are backfilled using the recorded confirmation event, with the creation timestamp as a fallback. Historical contact and campaign attribution stay unassigned until supported by an explicit record.
