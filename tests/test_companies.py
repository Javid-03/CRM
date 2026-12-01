"""Prove that provisioning two local operators creates independent identity stores."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.workspace import env_for, new_company  # noqa: E402
from suite.company import load_company  # noqa: E402


class CompanyWorkspaces(unittest.TestCase):
    def test_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = (Path(tmp) / slug for slug in ("north", "south"))
            new_company(first, "North Works", 8200)
            with self.assertRaises(SystemExit):
                new_company(second, "South Works", 8202)
            new_company(second, "South Works", 8300)
            north, south = (env_for("gateway", folder) for folder in (first, second))
            self.assertNotEqual(north["SECRET_KEY"], south["SECRET_KEY"])
            self.assertNotEqual(north["TOKEN_GATEWAY_CRM"], south["TOKEN_GATEWAY_CRM"])
            self.assertNotEqual(north["WORKSPACE_INSTANCE"], south["WORKSPACE_INSTANCE"])
            self.assertEqual(north["CRM_URL"], "http://127.0.0.1:8201")
            self.assertEqual(south["CRM_URL"], "http://127.0.0.1:8301")
            self.assertEqual(load_company(south["COMPANY_DIR"]).display_name, "South Works")
            for env in (north, south):
                subprocess.run(
                    [sys.executable, "manage.py", "migrate", "--noinput", "--verbosity=0"],
                    env=env,
                    cwd=ROOT,
                    check=True,
                )
            subprocess.run(
                [
                    sys.executable,
                    "manage.py",
                    "shell",
                    "-v",
                    "0",
                    "-c",
                    "from django.contrib.auth.models import User; User.objects.create_user('north-user')",
                ],
                env=north,
                cwd=ROOT,
                check=True,
            )
            for env, expected in [(north, 1), (south, 0)]:
                con = sqlite3.connect(os.path.join(env["STATE_DIR"], "gateway.sqlite3"))
                try:
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM auth_user").fetchone()[0], expected)
                finally:
                    con.close()


if __name__ == "__main__":
    unittest.main()
