"""Exercise five real HTTP processes using disposable databases and authenticated browser sessions."""

import json
import os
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

    def csrf(self):
        return next(c.value for c in self.cookies if c.name == "csrftoken")

    def login(self, name, password, landing="/"):
        self.client.open(self.base + "/login/").close()
        body = urlencode(
            {"username": name, "password": password, "csrfmiddlewaretoken": self.csrf()}
        ).encode()
        with self.client.open(self.base + "/login/", body) as res:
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
        cls.urls = {s: address() for s in SERVICES}
        cls.smtp = stack.enter_context(mail_sink())
        password = secrets.token_urlsafe(24)
        env = {
            **os.environ,
            "LOCAL_DEV": "1",
            "STATE_DIR": temp,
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
        cls.reader = Browser(cls.urls["gateway"])
        setup, token = cls.setup_url.split("#")
        cls.browser.client.open(setup).close()
        body = urlencode(
            {
                "csrfmiddlewaretoken": cls.browser.csrf(),
                "token": token,
                "username": "qa",
                "password1": password,
                "password2": password,
            }
        ).encode()
        with cls.browser.client.open(setup, body) as response:
            assert response.geturl() == cls.urls["gateway"] + "/", "Administrator setup failed."
        subprocess.run(
            [
                sys.executable,
                "manage.py",
                "shell",
                "-c",
                "import os; from django.contrib.auth.models import User, Group; "
                "u=User.objects.create_user('reader',password=os.environ['TEST_PASSWORD']); "
                "u.groups.add(Group.objects.get(name='inventory.read'))",
            ],
            cwd=ROOT,
            env=cls.gateway_env,
            stdout=logs,
            check=True,
        )
        cls.reader.login("reader", password)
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

    def test_access(self):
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
            page.get_by_label("Username").fill("qa")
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

    def test_marketing(self):
        req = self.browser.request

        def create(key, **data):
            return req("/api/crm/" + key, data, 201)

        def worker():
            subprocess.run(
                [sys.executable, "manage.py", "campaign_worker", "--once"],
                env=self.crm_env,
                cwd=ROOT,
                check=True,
            )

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
        worker()
        self.assertTrue(self.smtp.messages.empty())
        req(base + "/resume", {})
        worker()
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
        worker()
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
