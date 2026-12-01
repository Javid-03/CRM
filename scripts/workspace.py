"""Local lifecycle and credential bootstrap. Run with the project's Python interpreter."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("gateway", "crm", "inventory", "mes", "billing")
sys.path.insert(0, str(ROOT))
from suite.links import LINKS, key_name  # noqa: E402


def init_env(folder=ROOT):
    path = folder / ".env"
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


def read_env(folder):
    config = {}
    for line in (folder / ".env").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            config[key] = value
    return config


def company_folder(slug):
    if not slug:
        return ROOT
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", slug):
        raise SystemExit("Use a lowercase company ID with letters, digits and hyphens.")
    return ROOT / ".companies" / slug


def new_company(folder, name, port):
    if not name or not name.strip() or len(name) > 150 or len(name.splitlines()) != 1:
        raise SystemExit("Supply a company display name with --name.")
    if not port or not 1024 <= port <= 65531:
        raise SystemExit("Supply the first of five consecutive ports with --port (1024–65531).")
    if folder.exists():
        raise SystemExit("Company already exists. Edit its company/profile.json to change its branding.")
    root_env = read_env(ROOT) if (ROOT / ".env").exists() else {}
    occupied = [base_port({**root_env, **os.environ})] + [
        int(read_env(path.parent)["WORKSPACE_PORT"]) for path in folder.parent.glob("*/.env")
    ]
    if any(abs(port - existing) < len(SERVICES) for existing in occupied):
        raise SystemExit("Choose five ports outside the other workspaces' ranges.")
    folder.mkdir(parents=True)
    branding = folder / "company"
    branding.mkdir()
    profile = dict(
        display_name=name.strip(),
        logo_file="",
        legal_name="",
        registered_address="",
        gstin="",
        requires_irp=False,
        email="",
        phone="",
    )
    (branding / "profile.json").write_text(
        json.dumps(profile, indent=4, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (folder / ".env").write_text(f"WORKSPACE_PORT={port}\n", encoding="utf-8")
    init_env(folder)
    print(f"Created company profile at {branding / 'profile.json'}")


def instance_env(folder):
    if folder == ROOT:
        return {**read_env(folder), **os.environ}
    if not (folder / "company/profile.json").is_file() or not (folder / ".env").is_file():
        raise SystemExit("Initialize this workspace with init --company ID --name NAME --port PORT first.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MARKETING_")}
    return {
        **env,
        **read_env(folder),
        "WORKSPACE_INSTANCE": folder.name,
        "COMPANY_DIR": str(folder / "company"),
        "STATE_DIR": str(folder / ".state"),
    }


def base_port(env):
    try:
        port = int(env.get("WORKSPACE_PORT", "8100"))
        if 1024 <= port <= 65531:
            return port
    except ValueError:
        pass
    raise SystemExit("Choose a WORKSPACE_PORT between 1024 and 65531.")


def env_for(service, folder=ROOT):
    env = instance_env(folder)
    port = base_port(env)
    for index, name in enumerate(SERVICES):
        key = f"{name.upper()}_URL"
        if folder != ROOT or key not in env:
            env[key] = f"http://127.0.0.1:{port + index}"
    return {
        **env,
        "SERVICE": service,
        "LOCAL_DEV": "1",
        "PYTHONUTF8": "1",
        "DJANGO_SETTINGS_MODULE": "suite.settings",
    }


def manage(service, *args, folder=ROOT):
    subprocess.run([sys.executable, "manage.py", *args], env=env_for(service, folder), cwd=ROOT, check=True)


def run(folder=ROOT, only=None):
    from suite.company import DEFAULT_DIR, load_company

    env = instance_env(folder)
    company = load_company(env.get("COMPANY_DIR") or DEFAULT_DIR)
    if company.gstin and only in (None, "billing"):
        manage("billing", "sync_company", folder=folder)
    port = base_port(env)
    children = []
    try:
        for index, service in enumerate(SERVICES):
            if only and only != service:
                continue
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "manage.py",
                    "runserver",
                    f"127.0.0.1:{port + index}",
                    "--noreload",
                    *(["--insecure"] if service == "gateway" else []),
                ],
                env=env_for(service, folder),
                cwd=ROOT,
            )
            children.append(proc)
        if only in (None, "campaigns"):
            children.append(
                subprocess.Popen(
                    [sys.executable, "manage.py", "campaign_worker"], env=env_for("crm", folder), cwd=ROOT
                )
            )
        if only == "campaigns":
            print("Campaign worker started.", flush=True)
        else:
            bind_port = port + SERVICES.index(only or "gateway")
            print(f"{company.display_name} {only or 'workspace'}: http://127.0.0.1:{bind_port}", flush=True)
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
    parser.add_argument(
        "command", choices=["init", "migrate", "admin", "run", "check", "makemigrations", "restore"]
    )
    parser.add_argument("--archive", type=Path, help="Company backup ZIP for restore")
    parser.add_argument("--tenant", help="Registered company UUID for restore")
    parser.add_argument("--company", help="Isolated workspace ID")
    parser.add_argument(
        "--service", choices=(*SERVICES, "campaigns"), help="Run, check or migrate one service"
    )
    parser.add_argument("--name", help="Display name when initializing a new company")
    parser.add_argument("--port", type=int, help="First of five local ports for a new company")
    args = parser.parse_args()
    if args.service and (
        args.command not in ("run", "migrate", "check", "makemigrations", "restore")
        or (args.service == "campaigns" and args.command != "run")
    ):
        parser.error("--service selects a domain or gateway for maintenance, or any process for run.")
    if args.command == "restore" and (
        args.service not in SERVICES[1:] or not args.tenant or not args.archive
    ):
        parser.error("restore requires a domain --service, --tenant UUID and --archive ZIP.")
    folder = company_folder(args.company)
    if args.company and args.command == "init":
        new_company(folder, args.name, args.port)
    elif folder == ROOT:
        init_env()
    else:
        instance_env(folder)
        init_env(folder)
    if args.command == "restore":
        manage(
            args.service,
            "restore_company",
            str(args.archive.resolve()),
            "--tenant",
            args.tenant,
            folder=folder,
        )
    elif args.command == "admin":
        manage("gateway", "createsuperuser", folder=folder)
    elif args.command == "run":
        run(folder, args.service)
    elif args.command in ("migrate", "check", "makemigrations"):
        selected = [args.service] if args.service else SERVICES
        for service in selected:
            if args.command == "makemigrations":
                apps = ["suite", "identity"] if service == "gateway" else [service]
                manage(service, "makemigrations", *apps, folder=folder)
            else:
                manage(service, args.command, folder=folder)
        if args.command == "migrate" and "gateway" in selected:
            manage("gateway", "roles", folder=folder)
        if args.command == "migrate" and "billing" in selected:
            manage("billing", "sync_company", folder=folder)
