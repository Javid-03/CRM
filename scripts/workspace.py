"""Local lifecycle and credential bootstrap. Run with the project's Python interpreter."""

import argparse
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("gateway", "crm", "inventory", "mes", "billing")
PORTS = dict(zip(SERVICES, (8100, 8101, 8102, 8103, 8104)))
sys.path.insert(0, str(ROOT))
from suite.links import LINKS, key_name  # noqa: E402


def init_env():
    path = ROOT / ".env"
    keys = [
        "SECRET_KEY",
        "POSTGRES_PASSWORD",
        *(f"{s.upper()}_PASSWORD" for s in SERVICES),
        *(f"{s.upper()}_KEY" for s in SERVICES[1:]),
        *(key_name(*pair) for pair in LINKS),
    ]
    existing = {line.split("=", 1)[0] for line in path.read_text().splitlines()} if path.exists() else set()
    with path.open("a", encoding="utf-8") as stream:
        for key in (k for k in keys if k not in existing):
            stream.write(f"{key}={secrets.token_urlsafe(48)}\n")


def env_for(service):
    init_env()
    config = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            config[key] = value
    return {
        **config,
        **os.environ,
        "SERVICE": service,
        "LOCAL_DEV": "1",
        "PYTHONUTF8": "1",
        "DJANGO_SETTINGS_MODULE": "suite.settings",
    }


def manage(service, *args):
    subprocess.run([sys.executable, "manage.py", *args], env=env_for(service), cwd=ROOT, check=True)


def run():
    children = []
    try:
        for service in SERVICES:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "manage.py",
                    "runserver",
                    f"127.0.0.1:{PORTS[service]}",
                    "--noreload",
                    *(["--insecure"] if service == "gateway" else []),
                ],
                env=env_for(service),
                cwd=ROOT,
            )
            children.append(proc)
        children.append(
            subprocess.Popen([sys.executable, "manage.py", "campaign_worker"], env=env_for("crm"), cwd=ROOT)
        )
        print("Foundry workspace: http://127.0.0.1:8100", flush=True)
        while all(proc.poll() is None for proc in children):
            time.sleep(0.5)
        raise SystemExit("A service stopped. Check its startup output.")
    except KeyboardInterrupt:
        pass
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
        for proc in children:
            proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "migrate", "admin", "run", "check", "makemigrations"])
    args = parser.parse_args()
    init_env()
    if args.command == "admin":
        manage("gateway", "createsuperuser")
    elif args.command == "run":
        run()
    elif args.command in ("migrate", "check", "makemigrations"):
        for service in SERVICES:
            if args.command == "makemigrations":
                manage(service, "makemigrations", "suite" if service == "gateway" else service)
            else:
                manage(service, args.command)
        if args.command == "migrate":
            manage("gateway", "roles")
