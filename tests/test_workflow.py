"""Exercise five real HTTP processes using disposable databases and authenticated browser sessions."""

import base64
import hashlib
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, timedelta
from decimal import Decimal
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from zipfile import ZipFile

from smtp_capture import mail_sink

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from suite.links import LINKS, key_name  # noqa: E402

SERVICES = ("gateway", "crm", "inventory", "mes", "billing")


def address():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return "http://127.0.0.1:" + str(sock.getsockname()[1])


class Browser:
    def __init__(self, base):
        self.base = base
        self.cookies = CookieJar()
        self.client = build_opener(ProxyHandler({}), HTTPCookieProcessor(self.cookies))

    def csrf(self, path="/"):
        name = "admin_csrftoken" if path.startswith("/control/") or path == "/setup/" else "csrftoken"
        return next((c.value for c in self.cookies if c.name == name), "")

    def page(self, path, fields=None, status=200):
        body = (
            None
            if fields is None
            else urlencode({**fields, "csrfmiddlewaretoken": self.csrf(path)}, doseq=True).encode()
        )
        try:
            response = self.client.open(self.base + path, body)
        except HTTPError as exc:
            response = exc
        with response:
            page = response.read().decode()
            assert response.status == status, f"{path}: expected {status}, got {response.status}"
            return page

    def login(self, name, password, landing="/", path="/login/"):
        self.client.open(self.base + path).close()
        body = urlencode(
            {"username": name, "password": password, "csrfmiddlewaretoken": self.csrf(path)}
        ).encode()
        with self.client.open(self.base + path, body) as res:
            assert res.geturl() == self.base + landing, "Login failed"

    def request(self, path, data=None, status=200):
        body = None if data is None else json.dumps(data).encode()
        req = Request(
            self.base + path,
            data=body,
            headers={"X-CSRFToken": self.csrf(), "Content-Type": "application/json"},
        )
        try:
            response = self.client.open(req)
        except HTTPError as exc:
            response = exc
        with response:
            value = response.read()
            assert response.status == status, (
                f"{path}: expected {status}, got {response.status}: {value[:500]}"
            )
            return json.loads(value)


def stop_server(proc):
    if proc.poll() is None:
        if os.name == "nt":
            # Windows venv launchers spawn a second interpreter for runserver.
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=True)
        else:
            proc.terminate()
    proc.wait()


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        temp = stack.enter_context(tempfile.TemporaryDirectory())
        (Path(temp) / "logo.png").write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
        )
        (Path(temp) / "profile.json").write_text(
            json.dumps(
                {
                    "display_name": "Atlas & Works",
                    "logo_file": "logo.png",
                    "legal_name": "Atlas Works Private Limited",
                    "gstin": "27ABCDE1234F3Z5",
                    "registered_address": "Nashik",
                    "email": "support@example.test",
                    "phone": "+91 0000000000",
                }
            ),
            encoding="utf-8",
        )
        cls.urls = {s: address() for s in SERVICES}
        cls.smtp = stack.enter_context(mail_sink())
        password = secrets.token_urlsafe(24)
        env = {
            **os.environ,
            "LOCAL_DEV": "1",
            "STATE_DIR": temp,
            "COMPANY_DIR": temp,
            "DJANGO_SETTINGS_MODULE": "suite.settings",
            "SECRET_KEY": secrets.token_urlsafe(48),
            "TEST_PASSWORD": password,
            "MARKETING_SMTP_HOST": "127.0.0.1",
            "MARKETING_SMTP_PORT": str(cls.smtp.server_address[1]),
            "MARKETING_SMTP_TLS": "0",
            "MARKETING_FROM": "qa@example.test",
            "MARKETING_ORIGIN": cls.urls["gateway"],
            "MARKETING_SMTP_USER": "",
            "MARKETING_SMTP_PASSWORD": "",
            **{key_name(*pair): secrets.token_urlsafe(48) for pair in LINKS},
            **{s.upper() + "_URL": url for s, url in cls.urls.items()},
        }
        if os.getenv("WORKFLOW_POSTGRES") == "1":
            env["LOCAL_DEV"] = "0"
            env["LOCAL_HTTP"] = "1"
        logs = stack.enter_context(open(Path(temp) / "servers.log", "w+", encoding="utf-8"))

        def start(service):
            local = {**env, "SERVICE": service}
            if env["LOCAL_DEV"] == "0":
                local["DB_PASSWORD"] = env[service.upper() + "_PASSWORD"]

            def command(*args):
                subprocess.run(
                    [sys.executable, "manage.py", *args], cwd=ROOT, env=local, check=True, stdout=logs
                )

            command("migrate", "--noinput")
            if service == "crm":
                cls.crm_env = local
            if service == "gateway":
                command("roles")
                cls.setup_url = subprocess.check_output(
                    [sys.executable, "manage.py", "setup_link", "--origin", cls.urls[service]],
                    cwd=ROOT,
                    env=local,
                    text=True,
                ).strip()
                cls.gateway_env = local
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "manage.py",
                    "runserver",
                    cls.urls[service].split("//")[1],
                    "--noreload",
                    *(["--insecure"] if service == "gateway" else []),
                ],
                cwd=ROOT,
                env=local,
                stdout=logs,
                stderr=logs,
            )
            return proc

        for service in SERVICES:
            proc = start(service)
            stack.callback(stop_server, proc)
        for service, url in cls.urls.items():
            for _ in range(100):
                try:
                    with build_opener(ProxyHandler({})).open(url + "/healthz", timeout=1):
                        break
                except (OSError, URLError):
                    time.sleep(0.1)
            else:
                logs.flush()
                raise RuntimeError(f"{service} did not start: " + Path(logs.name).read_text()[-1500:])
        cls.browser = Browser(cls.urls["gateway"])
        cls.admin = Browser(cls.urls["gateway"])
        cls.reader = Browser(cls.urls["gateway"])
        applicant = Browser(cls.urls["gateway"])
        applicant.page("/register/")
        pending = applicant.page(
            "/register/",
            {
                "company_name": "First applicant",
                "username": "applicant",
                "email": "first@example.test",
                "password1": password,
                "password2": password,
            },
        )
        assert "pending owner approval" in pending
        assert "Administrator sign in" in applicant.page("/control/")
        setup, token = cls.setup_url.split("#")
        with cls.admin.client.open(setup) as response:
            assert "Atlas &amp; Works" in response.read().decode()
        body = urlencode(
            {
                "csrfmiddlewaretoken": cls.admin.csrf("/setup/"),
                "token": token,
                "username": "qa",
                "password1": password,
                "password2": password,
            }
        ).encode()
        with cls.admin.client.open(setup, body) as response:
            assert response.geturl() == cls.urls["gateway"] + "/control/", "Administrator setup failed."
        subprocess.run(
            [
                sys.executable,
                "manage.py",
                "shell",
                "-c",
                "import os; from django.contrib.auth.models import User, Group; "
                "u=User.objects.create_user('reader',password=os.environ['TEST_PASSWORD']); "
                "u.groups.add(Group.objects.get(name='inventory.read')); "
                "operator=User.objects.create_user('operator',password=os.environ['TEST_PASSWORD']); "
                "operator.groups.set(Group.objects.filter(name__endswith='.write'))",
            ],
            cwd=ROOT,
            env=cls.gateway_env,
            stdout=logs,
            check=True,
        )
        cls.reader.login("reader", password)
        cls.browser.login("operator", password)
        cls.customer_id = subprocess.check_output(
            [
                sys.executable,
                "manage.py",
                "shell",
                "-v",
                "0",
                "-c",
                "import os; from django.contrib.auth.models import User; print(User.objects.create_user('customer',password=os.environ['TEST_PASSWORD']).pk)",
            ],
            env=cls.gateway_env,
            cwd=ROOT,
            text=True,
        ).strip()
        cls.password = password

    def test_registered_companies_and_delegation(self):
        owner = self.admin
        account = {"name": "Common buyer", "billing_address": "Pune", "state_code": "27"}
        browsers = []
        policies = []
        ids = []
        for name in ("North", "South"):
            member = Browser(self.urls["gateway"])
            member.page("/register/")
            member.page(
                "/register/",
                {
                    "company_name": name,
                    "username": name,
                    "email": name + "@example.test",
                    "password1": self.password,
                    "password2": self.password,
                },
            )
            member.request("/api/crm/account", status=403)
            policy = re.search(
                r'href="(/control/company/[\w-]+/)">' + name + r"</a>", owner.page("/control/")
            )[1]
            owner.page(policy, {"status": "Active", "crm": "use", "inventory": "use"})
            self.assertIn("Administrator sign in", member.page("/control/"))
            ids.append(member.request("/api/crm/account", account, 201)["id"])
            member.request("/api/mes/workorder", status=403)
            self.assertEqual(member.request("/api/crm/account")["count"], 1)
            browsers.append(member)
            policies.append(policy)
        north, south = browsers
        north.request("/api/crm/account/" + ids[1], status=404)
        south.request("/api/crm/account/" + ids[0], status=404)
        cat = north.request("/api/inventory/category", {"name": "Common category", "schema": []}, 201)
        south.request(
            "/api/inventory/product",
            {
                "name": "Test",
                "sku": "X",
                "category": cat["id"],
                "hsn": "1234",
                "unit": "each",
                "tracking": "none",
            },
            422,
        )
        self.assertEqual(north.request("/api/inventory/category")["count"], 1)
        self.assertEqual(south.request("/api/inventory/category")["count"], 0)
        policy = policies[0]
        org_id = policy.split("/")[-2]
        self.check_registered_workflows(north, south, ids, cat, policy)
        self.check_company_exports(north, south, org_id, ids)
        owner.page(policy, {"status": "Active", "crm": "use", "inventory": "use"})
        rights = {"enabled": "on", "organizations": org_id, "modules": ["crm", "billing"]}
        console = owner.page(
            "/control/subadmin/new/",
            {
                **rights,
                "username": "regional",
                "email": "regional@example.test",
                "password1": self.password,
                "password2": self.password,
            },
        )
        edit = re.search(r'href="(/control/subadmin/\d+/)">regional</a>', console)[1]
        regional = Browser(self.urls["gateway"])
        regional.login("regional", self.password, landing="/control/", path="/control/login/")
        regional.page(policies[1], status=404)
        regional.page("/control/subadmin/new/", status=403)
        regional.page("/access/auth/user/", status=404)
        invalid = regional.page(policy, {"crm": "use", "billing": "use"})
        self.assertIn("Select a valid choice", invalid)
        north.request("/api/billing/invoice", status=403)
        regional.page(policy, {"crm": "use", "status": "Suspended"})
        regional.page(policy + "enter/", status=404)
        regional.request("/api/crm/account", status=401)
        for module in ("crm", "mes", "inventory", "billing"):
            owner.request("/api/" + module + "/schema", status=401)
        regional.page(policy, {"crm": ""})
        north.request("/api/crm/account", status=403)
        ledger = regional.page(policy, {"crm": "use"})
        self.assertIn("disabled → enabled", ledger)
        north.request("/api/crm/account")
        north.request("/api/crm/account", {**account, "name": "Enabled buyer"}, 201)
        owner.page(policy, {"status": "Suspended", "crm": "use", "inventory": "use"})
        north.request("/api/crm/account", status=403)
        self.check_platform_support(north, south, regional, policy, policies[1])
        north.page("/company-data/backup/", {}, status=403)
        self.assertEqual(south.request("/api/crm/account")["count"], 1)
        owner.page(edit, {"modules": "crm", "organizations": org_id})
        regional.request("/api/crm/account", status=401)
        self.assertIn("Administrator sign in", regional.page(policy))

    def check_company_exports(self, north, south, tenant, accounts):
        north.request("/api/inventory/location", {"code": "RACK", "name": "North rack", "kind": "Rack"}, 201)
        north.request(
            "/api/inventory/movement",
            {"reference": "RECEIPT", "lines": [{"sku": "N-1", "to": "RACK", "quantity": "3"}]},
            201,
        )
        self.assertIn("Download backup", north.page("/company-data/"))
        self.assertIn("N-1", north.page("/company-data/reports/inventory/"))
        self.assertIn("SO-local", north.page("/company-data/reports/billing/"))
        self.assertNotIn("SO-local", south.page("/company-data/reports/crm/"))
        south.page("/company-data/reports/billing/", status=403)
        self.reader.page("/company-data/", status=403)
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "backup.zip"
            for member in (south, north):
                form = urlencode({"csrfmiddlewaretoken": member.csrf()}).encode()
                with member.client.open(member.base + "/company-data/backup/", form) as response:
                    self.assertEqual(response.headers.get_content_type(), "application/zip")
                    blob = response.read()
                with ZipFile(io.BytesIO(blob)) as zipped:
                    manifest = json.loads(zipped.read("manifest.json"))
                    companies = [
                        json.loads(line)["pk"]
                        for line in zipped.read("crm.jsonl").splitlines()[1:]
                        if json.loads(line)["model"] == "crm.account"
                    ]
                    self.assertEqual(companies, [accounts[0 if member is north else 1]])
                    if member is south:
                        self.assertEqual(set(manifest["services"]), {"crm", "inventory"})
                        continue
                    self.assertEqual(manifest["company_id"], tenant)
                    self.assertEqual(set(manifest["services"]), set(SERVICES[1:]))
                    archive.write_bytes(blob)
                    for service, details in manifest["services"].items():
                        data = zipped.read(service + ".jsonl")
                        self.assertEqual(hashlib.sha256(data).hexdigest(), details["sha256"])
                        self.check_restore(tmp, archive, tenant, service, data)

    def check_restore(self, tmp, archive, tenant, service, data):
        env = {
            **self.crm_env,
            "STATE_DIR": tmp,
            "SERVICE": service,
            "RECOVERY_TENANT": tenant,
        }
        if env["LOCAL_DEV"] == "0":
            import psycopg
            from psycopg import sql

            schema = "recovery_" + secrets.token_hex(10)
            env.update(DB_PASSWORD=env[service.upper() + "_PASSWORD"], PGOPTIONS="-c search_path=" + schema)
            conn = psycopg.connect(
                host=env["DB_HOST"],
                dbname=service,
                user=service,
                password=env["DB_PASSWORD"],
                autocommit=True,
            )
            self.addCleanup(conn.close)
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            self.addCleanup(conn.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

        def run(*args, check=True):
            return subprocess.run(
                [sys.executable, "manage.py", *args],
                env=env,
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=check,
            )

        run("migrate", "--noinput")
        args = ("restore_company", str(archive), "--tenant", tenant)
        if service == "inventory":
            bad_archive = Path(tmp) / "damaged.zip"
            with ZipFile(archive) as source, ZipFile(bad_archive, "w") as dest:
                manifest = json.loads(source.read("manifest.json"))
                manifest["services"][service]["sha256"] = "0" * 64
                dest.writestr("manifest.json", json.dumps(manifest))
                dest.writestr(service + ".jsonl", data)
            failed = run("restore_company", str(bad_archive), "--tenant", tenant, check=False)
            self.assertIn("integrity check failed", failed.stderr)
        result = run(*args, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(run(*args, check=False).returncode, 0)
        result = run(
            "shell",
            "-v",
            "0",
            "-c",
            "import os,sys; from uuid import UUID; from suite.tenancy import Scope,current; "
            "from suite.company_export import write_snapshot; "
            "current.set(Scope(UUID(os.environ['RECOVERY_TENANT']))); write_snapshot(sys.stdout)",
        )

        def records(lines):
            rows = [json.loads(line) for line in lines.splitlines()[1:]]
            for row in rows:
                if row["model"] == "billing.series":
                    # The fiscal counter is identified by seller and year. Its integer key is local.
                    del row["pk"]
            return rows

        self.assertEqual(records(result.stdout), records(data))

    def check_platform_support(self, north, south, regional, policy, other_policy):
        topic = "Unable to use my company workspace"
        ticket = north.page("/support/", {"subject": topic, "message": "Can you review our access?"})
        self.assertIn(topic, ticket)
        listing = regional.page(policy)
        route = re.search(r'href="([^"]+/support/\d+/)">' + topic, listing)[1]
        ticket_id = route.split("/")[-2]
        member_path = "/support/" + ticket_id + "/"
        south.page(member_path, status=404)
        regional.page(other_policy + "support/" + ticket_id + "/", status=404)
        regional.page(route, {"message": "Your approval is under review."})
        regional.page(route, {"action": "resolve"})
        self.assertIn("Your approval is under review.", north.page(member_path))
        self.assertIn("Resolved", north.page(member_path))
        north.page(member_path, {"action": "resolve"}, status=403)
        north.page(member_path, {"message": "I still need access."})
        self.assertIn("I still need access.", self.admin.page(route))

    def check_registered_workflows(self, north, south, account_ids, category, policy):
        all_modules = dict.fromkeys(("crm", "inventory", "billing", "mes"), "use")
        self.admin.page(policy, {"status": "Active", **all_modules})
        north.request(
            "/api/inventory/product",
            {
                "name": "North unit",
                "sku": "N-1",
                "category": category["id"],
                "hsn": "8479",
                "unit": "each",
                "tracking": "none",
            },
            201,
        )
        order = {
            "reference": "SO-local",
            "delivery_address": "Pune",
            "lines": [{"sku": "N-1", "quantity": "1", "gst": "18", "price": "100"}],
        }
        south.request("/api/crm/order", {**order, "account": account_ids[1]}, 422)
        quote = north.request("/api/crm/order", {**order, "account": account_ids[0]}, 201)
        north.request("/api/crm/order/" + quote["id"] + "/confirm", {})
        north.request("/api/mes/workcenter", {"code": "WC", "name": "Assembly", "area": "Bay 1"}, 201)
        seller = north.request(
            "/api/billing/seller",
            {"name": "North supplier", "gstin": "27ABCDE1234F3Z5", "address": "Pune", "state_code": "27"},
            201,
        )
        bill = north.request(
            "/api/billing/invoice",
            {
                "order": order["reference"],
                "seller": seller["id"],
                "place": "27",
                "due": date.today().isoformat(),
            },
            201,
        )
        self.assertEqual(bill["document"]["brand"]["name"], "North")
        self.assertEqual(bill["document"]["lines"][0]["description"], "North unit")

        north.request(
            "/api/crm/contact",
            {"name": "North lead", "email": "north-lead@example.test", "email_opt_in": True},
            201,
        )
        segment = north.request("/api/crm/segment", {"name": "North leads"}, 201)
        campaign = north.request(
            "/api/crm/campaign",
            {
                "name": "North campaign",
                "mode": "Preview",
                "segment": segment["id"],
                "cost": "0",
                "steps": [{"delay_days": 0, "subject": "Hello", "body": "Welcome {name}"}],
            },
            201,
        )
        path = "/api/crm/campaign/" + campaign["id"]
        north.request(path + "/launch", {})
        self.admin.page(policy, {"status": "Suspended", **all_modules})
        self.run_worker()
        self.admin.page(policy, {"status": "Active", **all_modules})
        self.assertEqual(north.request(path)["status"], "Running")
        self.run_worker()
        self.assertEqual(north.request(path)["status"], "Completed")

    def run_worker(self):
        subprocess.run(
            [sys.executable, "manage.py", "campaign_worker", "--once"], env=self.crm_env, cwd=ROOT, check=True
        )

    def test_separate_logins(self):
        both = Browser(self.urls["gateway"])
        for path, name in (("/control/login/", "operator"), ("/login/", "qa")):
            both.page(path)
            page = both.page(path, {"username": name, "password": self.password})
            self.assertIn("correct username and password", page)
        both.login("qa", self.password, landing="/control/", path="/control/login/")
        self.assertIn("Owner console", both.page("/control/"))
        self.assertIn("Company sign in", both.page("/"))
        both.request("/api/billing/invoice", status=401)
        both.login("reader", self.password)
        self.assertIn("Owner console", both.page("/control/"))
        both.request("/api/inventory/product")
        both.request("/api/billing/invoice", status=403)
        self.assertIn("Administrator sign in", both.page("/control/logout/", {}))
        self.assertIn("Administrator sign in", both.page("/control/"))
        both.request("/api/inventory/product")
        both.login("qa", self.password, landing="/control/", path="/control/login/")
        self.assertIn("Company sign in", both.page("/logout/", {}))
        both.request("/api/inventory/product", status=401)
        self.assertIn("Owner console", both.page("/control/"))

    def test_company_registration_with_pre_split_session(self):
        browser = Browser(self.urls["gateway"])
        browser.login("qa", self.password, landing="/control/", path="/control/login/")
        # Previous gateway releases stored the owner's login in the ordinary session cookie.
        legacy = next(c for c in browser.cookies if c.name == "admin_sessionid")
        browser.cookies.clear(legacy.domain, legacy.path, legacy.name)
        legacy.name = "sessionid"
        browser.cookies.set_cookie(legacy)
        # A subsequent administrator login creates a separate, valid console session.
        browser.login("qa", self.password, landing="/control/", path="/control/login/")
        with browser.client.open(browser.base + "/register") as response:
            self.assertEqual(response.geturl(), browser.base + "/register/")
            self.assertIn("<h1>Register a company</h1>", response.read().decode())
        invalid = browser.page("/register/", {})
        self.assertIn("This field is required", invalid)
        self.assertNotIn("/control/login/", invalid)
        fields = {
            "company_name": "New applicant",
            "username": "new-applicant",
            "email": "new@example.test",
            "password1": self.password,
            "password2": self.password,
        }
        self.assertIn("pending owner approval", browser.page("/register/", fields))
        self.assertIn("Owner console", browser.page("/control/"))
        self.assertIn("<h1>Register a company</h1>", browser.page("/register/"))
        self.assertIn("pending owner approval", browser.page("/"))
        browser.page("/logout/", {})
        self.assertIn("Owner console", browser.page("/control/"))
        browser.login("new-applicant", self.password, path="/login/?next=/control/")
        self.assertIn("pending owner approval", browser.page("/"))
        self.assertNotIn("/control/login/", browser.page("/login/"))

    def test_access(self):
        for path in ("/login/", "/", "/access/", "/unsubscribe/example/"):
            with self.browser.client.open(self.urls["gateway"] + path) as response:
                page = response.read().decode()
                self.assertIn("Atlas &amp; Works", page)
                self.assertIn("data:image/png;base64,", page)
        self.reader.request("/api/inventory/product")
        self.reader.request("/api/inventory/product", {}, 403)
        self.reader.request("/api/billing/invoice", status=403)
        with self.assertRaises(HTTPError) as denied:
            self.reader.client.open(self.urls["inventory"] + "/v1/product")
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()
        with self.assertRaises(HTTPError) as csrf:
            self.browser.client.open(self.urls["gateway"] + "/api/crm/account", b"{}")
        self.assertEqual(csrf.exception.code, 403)
        csrf.exception.close()

    @unittest.skipUnless(
        os.getenv("CHROME_BIN"), "Set CHROME_BIN to enable the optional Playwright browser test."
    )
    def test_browser(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ["CHROME_BIN"])
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(self.urls["gateway"])
            page.get_by_role("link", name="Register a company").click()
            page.get_by_role("heading", name="Register a company").wait_for()
            self.assertEqual(page.url, self.urls["gateway"] + "/register/")
            page.get_by_role("link", name="Company sign in").click()
            page.get_by_label("Username").fill("operator")
            page.get_by_label("Password").fill(self.password)
            page.get_by_role("button", name="Open workspace").click()
            page.get_by_role("heading", name="Operations overview").wait_for()
            page.locator("#nav").get_by_role("link", name="Sales CRM").click()
            page.get_by_role("link", name="Accounts", exact=True).click()
            page.get_by_role("button", name="+ New account").click()
            page.get_by_label("Name", exact=True).fill("Browser buyer")
            page.get_by_label("Billing address").fill("Bengaluru")
            page.get_by_label("State code").fill("29")
            page.get_by_role("button", name="Save", exact=True).click()
            page.get_by_role("heading", name="Browser buyer").wait_for()
            page.get_by_role("link", name="Reports", exact=True).click()
            page.get_by_role("heading", name="Sales and customer retention").wait_for()
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("#nav").get_by_role("link", name="Overview").click()
            page.get_by_role("heading", name="Operations overview").wait_for()
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            self.assertEqual(errors, [])
            browser.close()

    def test_order_to_cash(self):
        request = self.browser.request

        def create(service, resource, **data):
            return request(f"/api/{service}/{resource}", data, 201)

        def action(service, resource, obj, name, **data):
            return request(f"/api/{service}/{resource}/{obj['id']}/{name}", data)

        future = (date.today() + timedelta(days=30)).isoformat()
        cat = create(
            "inventory",
            "category",
            name="Components",
            schema=[{"key": "grade", "type": "choice", "required": True, "options": ["A", "B"]}],
        )
        for sku in ["RAW", "UNIT"]:
            product = {
                "sku": sku,
                "name": sku,
                "category": cat["id"],
                "unit": "each",
                "hsn": "8479",
                "tracking": "lot",
            }
            request("/api/inventory/product", {**product, "attributes": {"grade": "X"}}, 422)
            create("inventory", "product", **product, attributes={"grade": "A"})
        main = create("inventory", "location", code="PLANT", name="Main plant", kind="Factory")
        create(
            "inventory",
            "location",
            code="BIN",
            name="Rack A",
            kind="Rack",
            parent=main["id"],
            category=cat["id"],
        )
        create(
            "inventory",
            "movement",
            reference="GR-1",
            lines=[{"sku": "RAW", "to": "BIN", "quantity": "6", "lot": "R1"}],
        )
        request(
            "/api/inventory/movement",
            {
                "reference": "FAIL",
                "lines": [
                    {"sku": "UNIT", "to": "BIN", "lot": "bad", "quantity": "2"},
                    {"sku": "RAW", "from": "BIN", "lot": "R1", "quantity": "20"},
                ],
            },
            422,
        )
        self.assertEqual(request("/api/inventory/balance")["count"], 1)
        acc = create(
            "crm", "account", name="Buyer", billing_address="Mumbai", state_code="27", gstin="27ABCDE1234F1Z5"
        )
        person = create(
            "crm",
            "contact",
            account=acc["id"],
            name="Sales contact",
            email="sales@example.test",
            email_opt_in=True,
        )
        segment = create("crm", "segment", name="Order source")
        campaign = create(
            "crm",
            "campaign",
            name="Trade show",
            segment=segment["id"],
            mode="Email",
            cost="60",
            steps=[{"delay_days": 0, "subject": "Thanks", "body": "Thank you for visiting"}],
        )
        action("crm", "campaign", campaign, "launch")
        opp = create(
            "crm",
            "opportunity",
            name="Factory order",
            account=acc["id"],
            owner="QA",
            value="200",
            target=future,
            contact=person["id"],
        )
        forecast = request("/api/crm/reports")["forecast"]
        self.assertTrue(any(Decimal(row["expected"]) >= 20 for row in forecast))
        for stage in ["qualified", "proposal", "won"]:
            action("crm", "opportunity", opp, stage)
        task = create(
            "crm", "activity", subject="Site visit", kind="Meeting", account=acc["id"], owner="QA", due=future
        )
        action("crm", "activity", task, "complete")
        order = create(
            "crm",
            "order",
            reference="SO-1",
            account=acc["id"],
            opportunity=opp["id"],
            contact=person["id"],
            campaign=campaign["id"],
            delivery_address="Mumbai",
            lines=[{"sku": "UNIT", "quantity": "2", "price": "100", "discount": "10", "gst": "18"}],
        )
        action("crm", "order", order, "confirm")
        history = request("/api/crm/contact/" + person["id"] + "/history")
        self.assertEqual(history["purchases"][0]["reference"], "SO-1")
        reports = request("/api/crm/reports")
        roi = next(c for c in reports["campaigns"] if c["campaign"] == "Trade show")
        self.assertEqual(Decimal(roi["roi"]), 200)
        self.assertEqual(Decimal(reports["trend"][-1]["bookings"]), 180)
        center = create("mes", "workcenter", code="WC", name="Assembly", area="Bay 1")
        recipe = create(
            "mes",
            "recipe",
            reference="R1",
            sku="UNIT",
            components=[{"sku": "RAW", "quantity": "2"}],
            routing=[{"operation": "Assemble"}],
        )
        work = create(
            "mes",
            "workorder",
            reference="WO-1",
            sales_order="SO-1",
            recipe=recipe["id"],
            center=center["id"],
            scheduled=future,
            planned="3",
            allocations=[{"sku": "RAW", "location": "BIN", "lot": "R1", "quantity": "6"}],
            destination="BIN",
            lot="F1",
        )
        action("mes", "workorder", work, "start")
        action("mes", "workorder", work, "pause", reason="Tool change")
        action("mes", "workorder", work, "resume")
        action("mes", "workorder", work, "advance", sequence="1", operator="Lead operator")
        action(
            "mes", "workorder", work, "inspect", good="2", scrap="1", inspection="Visual inspection completed"
        )
        action("mes", "workorder", work, "finish")
        action(
            "crm",
            "order",
            order,
            "allocate",
            allocations=[{"sku": "UNIT", "location": "BIN", "lot": "F1", "quantity": "2"}],
        )
        action("crm", "order", order, "ship")
        self.assertTrue(all(float(b["quantity"]) == 0 for b in request("/api/inventory/balance")["items"]))
        seller = create(
            "billing",
            "seller",
            name="Factory",
            gstin="27ABCDE1234F2Z5",
            address="Pune",
            state_code="27",
            requires_irp=False,
        )
        inv = create("billing", "invoice", order="SO-1", seller=seller["id"], place="27", due=future)
        self.assertEqual(inv["document"]["totals"]["cgst"], "16.20")
        self.assertEqual(inv["document"]["totals"]["sgst"], "16.20")
        self.assertEqual(inv["total"], "212.40")
        payment = {"reference": "UTR1", "amount": "100", "method": "UPI"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(lambda _: action("billing", "invoice", inv, "payment", **payment), range(2))
            )
        self.assertEqual({v["paid"] for v in results}, {"100.00"})
        endpoint = "/api/billing/invoice/" + inv["id"] + "/payment"
        request(endpoint, {"reference": "UTR2", "amount": "200", "method": "Bank"}, 422)
        self.assertEqual(
            action("billing", "invoice", inv, "payment", reference="UTR2", amount="112.40", method="Bank")[
                "status"
            ],
            "Paid",
        )
        self.assertEqual(request("/api/billing/payment")["count"], 2)
        self.assertEqual(len(request("/overview")), 4)
        primary_order = create(
            "crm",
            "order",
            reference="SO-PRIMARY",
            account=acc["id"],
            delivery_address="Mumbai",
            lines=[{"sku": "UNIT", "quantity": "1", "price": "10", "gst": "18"}],
        )
        action("crm", "order", primary_order, "confirm")
        primary = create("billing", "invoice", order="SO-PRIMARY", place="27", due=future)
        self.assertEqual(primary["document"]["seller"]["name"], "Atlas Works Private Limited")
        self.assertEqual(primary["document"]["seller"]["gstin"], "27ABCDE1234F3Z5")
        self.assertEqual(primary["document"]["brand"]["email"], "support@example.test")
        self.assertTrue(primary["document"]["brand"]["logo"].startswith("data:image/png;base64,"))

    def test_marketing(self):
        req = self.browser.request

        def create(key, **data):
            return req("/api/crm/" + key, data, 201)

        lead = create(
            "contact",
            name="Asha",
            email="asha@example.test",
            lifecycle="Prospect",
            interests="Machining",
            email_opt_in=True,
        )
        create("contact", name="Unsubscribed", email="other@example.test", interests="Machining")
        create(
            "activity",
            subject="Discovery call",
            kind="Call",
            contact=lead["id"],
            owner="Sales",
            due=date.today().isoformat(),
        )
        group = create("segment", name="Machining prospects", lifecycle="Prospect", interest="machining")
        self.assertEqual(req("/api/crm/segment/" + group["id"] + "/audience")["count"], 1)
        campaign = create(
            "campaign",
            name="Nurture",
            segment=group["id"],
            mode="Email",
            cost="100",
            steps=[
                {"delay_days": 0, "subject": "Welcome", "body": "Hello {name}"},
                {"delay_days": 1, "subject": "Next steps", "body": "How can we help?"},
            ],
        )
        base = "/api/crm/campaign/" + campaign["id"]
        req(base + "/launch", {})
        req(base + "/pause", {})
        self.run_worker()
        self.assertTrue(self.smtp.messages.empty())
        req(base + "/resume", {})
        self.run_worker()
        mail = self.smtp.messages.get(timeout=2)
        self.assertEqual(mail["To"], "asha@example.test")
        self.assertIn("Hello Asha", mail.get_content())
        url = mail.get_content().split("Unsubscribe: ")[1].strip()
        self.browser.client.open(url).close()
        self.browser.client.open(
            url, urlencode({"csrfmiddlewaretoken": self.browser.csrf()}).encode()
        ).close()
        subprocess.run(
            [
                sys.executable,
                "manage.py",
                "shell",
                "-v",
                "0",
                "-c",
                "from services.crm.models import Delivery; from django.utils import timezone; Delivery.objects.filter(status='Queued').update(due=timezone.now())",
            ],
            cwd=ROOT,
            env=self.crm_env,
            check=True,
        )
        self.run_worker()
        self.assertTrue(self.smtp.messages.empty())
        self.assertEqual(req(base)["status"], "Completed")
        hist = req("/api/crm/contact/" + lead["id"] + "/history")
        self.assertEqual({d["status"] for d in hist["campaigns"]}, {"Sent", "Skipped"})
        self.assertEqual(hist["interactions"][0]["subject"], "Discovery call")

    def test_portal(self):
        req = self.browser.request
        acct = req(
            "/api/crm/account", {"name": "Portal account", "billing_address": "Pune", "state_code": "27"}, 201
        )
        customer = req(
            "/api/crm/contact",
            {
                "name": "Customer",
                "account": acct["id"],
                "email": "buyer@example.test",
                "portal_user_id": self.customer_id,
            },
            201,
        )
        other = req(
            "/api/crm/case",
            {
                "subject": "Private",
                "description": "Other customer information",
                "account": acct["id"],
                "priority": "Normal",
                "owner": "Support",
            },
            201,
        )
        client = Browser(self.urls["gateway"])
        client.login("customer", self.password, landing="/portal/")

        def post(path, **data):
            with client.client.open(
                client.base + path, urlencode({**data, "csrfmiddlewaretoken": client.csrf()}).encode()
            ) as res:
                return res.geturl(), res.read().decode()

        url, _ = post(
            "/portal/", action="create", subject="Pump stalled", description="Motor stops during start"
        )
        path = url.removeprefix(client.base)
        pk = path.strip("/").split("/")[-1]
        post(path, action="message", body="Measured temperature")
        req("/api/crm/case/" + pk + "/reply", {"channel": "Chat", "body": "Replacement arranged"})
        req("/api/crm/case/" + pk + "/resolve", {"resolution": "Replaced pump"})
        _, html = post(path, action="feedback", rating="5", feedback="Runs well")
        self.assertIn("Replacement arranged", html)
        self.assertEqual(req("/api/crm/case/" + pk)["rating"], 5)
        self.assertEqual(req("/api/crm/contact/" + customer["id"] + "/history")["support"][0]["id"], pk)
        with self.assertRaises(HTTPError) as denied:
            post("/portal/" + other["id"] + "/", action="message", body="test")
        self.assertEqual(denied.exception.code, 404)
        denied.exception.close()
        client.request("/api/crm/reports", status=403)

    def test_edit_conflict(self):
        endpoint = "/api/crm/account"
        data = {"name": "Editable buyer", "billing_address": "Mumbai", "state_code": "27"}
        created = self.browser.request(endpoint, data, 201)
        endpoint += "/" + created["id"]
        update = {**data, "billing_address": "Pune", "_updated": created["updated"]}
        self.assertEqual(self.browser.request(endpoint, update)["billing_address"], "Pune")
        self.browser.request(endpoint, update, 409)

    def test_tax_policy(self):
        from services.billing.india import calculate, financial_year

        line = {"quantity": "3", "price": "100.00", "gst": "18", "discount": "10", "cess": "1"}
        _, totals = calculate([line], "27", "29")
        self.assertEqual(totals["igst"], "48.60")
        self.assertEqual(totals["cess_amount"], "2.70")
        self.assertEqual(totals["total"], "321.30")
        _, totals = calculate([line], "04", "04")
        self.assertEqual(totals["utgst"], "24.30")
        self.assertEqual(totals["sgst"], "0.00")
        self.assertEqual(financial_year(date(2026, 3, 31)), 2025)
        self.assertEqual(financial_year(date(2026, 4, 1)), 2026)

    def test_trends_and_legacy_bookings(self):
        # Recreate four pre-upgrade bookings and their original confirmation audit timestamps.
        fixture = """
from datetime import timedelta
from importlib import import_module
from django.apps import apps
from django.db import connection
from django.utils import timezone
from services.crm.models import Account, Order
from suite.models import Event

this_month = timezone.localtime().replace(day=1, hour=12)
previous = (this_month - timedelta(days=1)).replace(day=1)
earlier = (previous - timedelta(days=1)).replace(day=1)
for month, buyers in [(earlier, ['A','B']), (previous, ['A','C'])]:
    for buyer in buyers:
        account, _ = Account.objects.get_or_create(name='Retention '+buyer,defaults={'billing_address':'Pune','state_code':'27'})
        order = Order.objects.create(reference=f'{month:%Y%m}-{buyer}',account=account,status='Confirmed',
            delivery_address='Pune',lines=[{'quantity':'2','price':'50.00','discount':'10'}])
        event = Event.objects.create(actor='test',resource='order',record_id=order.pk,description='Confirm order · '+order.reference)
        Event.objects.filter(pk=event.pk).update(created=month)
import_module('services.crm.migrations.0005_backfill_bookings').backfill(apps,connection.schema_editor())
"""
        subprocess.run(
            [sys.executable, "manage.py", "shell", "-v", "0", "-c", fixture],
            cwd=ROOT,
            env=self.crm_env,
            check=True,
        )
        month = self.browser.request("/api/crm/reports")["trend"][-2]
        self.assertEqual(month["buyers"], 2)
        self.assertEqual(month["retained"], 1)
        self.assertEqual(Decimal(month["retention"]), 50)
        self.assertEqual(Decimal(month["bookings"]), 180)


if __name__ == "__main__":
    unittest.main(verbosity=2)
