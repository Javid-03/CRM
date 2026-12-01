# Company branding and onboarding

## Register and approve a company

1. From the sign-in screen choose **Register a company**, or open `/register/`. Enter the company name, a unique login username, an email address and a password. Registration signs the user in to a pending workspace.
2. Sign in as the platform owner at `/control/login/`, open **Administration** and select the company. Choose **Active** and select **Use** or **Do not use** for CRM, inventory, manufacturing and billing. Save the changes. The user can now refresh their workspace or sign in again.
3. To give a colleague access, the owner can open that company in **Administration → Add login**. Staff logins inherit the enabled services. Customer-portal logins use the numeric login ID shown here to link a CRM contact. Each company configures its own seller registrations in Billing.
4. To delegate administration, the owner chooses **Create subadmin**, sets a login and selects companies and modules. A subadmin can support the assigned companies, view their access ledgers and adjust the selected modules within the owner's limits. The owner can change the assignments, disable the subadmin, reset its password or suspend a company. Changes apply on the next request.

Company staff sign in at `/login/`. Owners and subadmins sign in at `/control/login/` and work exclusively in the administration console. Both sessions can coexist in one browser. A company member can raise a **Platform support** request at `/support/` during onboarding, normal operation or suspension. The owner or an assigned subadmin can reply, resolve or reopen it from the company page. The access ledger on that page records approvals, suspensions, service permission changes, new company logins and subadmin assignment changes. Existing companies receive an opening record of their access at the time of upgrade.

Selecting **Use** enables the full service for the company's staff. Turning a service off preserves its records. Existing company View and View and edit grants both migrate to Use. Customer-portal logins retain their separate ticket-only access.

In **Reports and backups**, active company staff can download their company's confirmed sales, stock on hand, production yield and invoice balances as CSVs for the enabled modules. **Download backup** produces a company-scoped ZIP for recovery. See [Backup and recovery](operations.md#backup-and-recovery).

Companies in one installation share a gateway and domain services. Each domain scopes its business data to the authenticated company. Registration provisions the company's workspace without additional servers, databases or port assignments. Existing pre-registration business records and operator group assignments stay in the original workspace.

When upgrading an older installation with multiple superusers, set `$env:PLATFORM_OWNER_USERNAME` to the exact active owner's username before migrating. The remaining superusers become subadmins with empty company and module assignments. On a new installation, claim the owner through the setup link or the local `admin` command.

## Edit the platform owner's branding

In VS Code, open `company/profile.json`. Set `display_name` to the name customers should see. Put your logo in the same directory and set `logo_file` to its filename, for example `logo.png`. PNG, JPEG and WebP files up to 256 KiB are supported. An empty filename uses the built-in mark.

| Setting | Used for |
| --- | --- |
| `display_name`, `logo_file` | Platform sign-in, registration, setup, owner console and original workspace. Registered companies use their own company name in their workspace and on new invoices and campaign emails. |
| `legal_name`, `registered_address`, `gstin` | Primary seller in the original workspace. A blank legal name uses the display name. The first two GSTIN digits identify the seller's state. Registered companies choose their own seller at invoice creation. |
| `requires_irp` | Primary seller's B2B registration requirement. Set this for the actual seller. |
| `email`, `phone` | Public contact details on customer-facing pages and new invoices. SMTP authentication and the authorized sending mailbox are configured in the workspace's private environment. |

After saving the profile, restart the local launcher. Apply migrations once when upgrading an existing installation.

```powershell
.\.venv\Scripts\python.exe scripts/workspace.py migrate
.\.venv\Scripts\python.exe scripts/workspace.py run
```

For a Compose deployment, rerun `python scripts/deploy.py`. The launcher and deployment script sync the primary GST registration. New invoices store the brand, logo, supplier and contact details at issue time. Earlier invoices keep their original snapshots. Infrastructure project IDs, volume names and signing keys stay stable across a rename so existing data and users remain accessible.

## Provision a separate platform installation in VS Code

Open a PowerShell terminal in the repository. These commands create an independent workspace called `acme`. Choose your own ID, display name and first port.

```powershell
.\.venv\Scripts\python.exe scripts/workspace.py init --company acme --name "Acme Industries" --port 8200
```

Edit `.companies/acme/company/profile.json` and place the logo beside it. Next, initialize the databases, choose the company's administrator username and password, and start its services.

```powershell
.\.venv\Scripts\python.exe scripts/workspace.py migrate --company acme
.\.venv\Scripts\python.exe scripts/workspace.py admin --company acme
.\.venv\Scripts\python.exe scripts/workspace.py run --company acme
```

Open [the example workspace](http://127.0.0.1:8200/). That installation has its own platform owner, registered companies, ports 8200–8204, five SQLite databases under `.companies/acme/.state`, service secrets under `.companies/acme/.env` and login sessions. The default local workspace uses ports 8100–8104. Press Ctrl+C in the corresponding terminal to stop a workspace.

## Deploy a separate installation with PostgreSQL

After the same `init --company` step, edit the company's profile. For loopback testing, set `LOCAL_HTTP=1` in its private `.env`. Deploy from the repository root.

```powershell
python scripts/deploy.py --company acme
docker compose -p crm-company-acme --env-file .companies/acme/.env exec -T gateway python manage.py setup_link
```

Give the generated one-hour link to the company's first administrator. Use `setup_link --origin https://your-company-host.example` behind a production HTTPS proxy. Each named Compose project has its own network, PostgreSQL volume, role passwords and service credentials. The example publishes its gateway on port 8200. Choose either local development or Compose when using a company's assigned port. See [Operations](operations.md) for TLS, SMTP and backups.

## Add a business as a sales customer

Use **Sales CRM → Accounts → New account** for a business buying from the current company. Add its contacts and, if needed, link a contact to a customer portal login. Businesses that need an operating workspace for their own teams use the registration page.
