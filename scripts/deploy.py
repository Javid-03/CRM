"""Build images, migrate each database once, and launch the Compose deployment."""

import argparse
import subprocess

from workspace import ROOT, SERVICES, company_folder, init_env, instance_env

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--company", help="Deploy an initialized company workspace")
    folder = company_folder(parser.parse_args().company)
    if folder != ROOT:
        instance_env(folder)
    init_env(folder)
    env = instance_env(folder)
    options = []
    if folder != ROOT:
        options = ["-p", f"crm-company-{folder.name}", "--env-file", str(folder / ".env")]
        env.update(COMPANY_PROFILE_DIR=str(folder / "company"), GATEWAY_PORT=env["WORKSPACE_PORT"])

    def compose(*args):
        subprocess.run(["docker", "compose", *options, *args], env=env, cwd=ROOT, check=True)

    compose("build", "gateway")
    compose("up", "-d", "--wait", "db")
    for service in SERVICES:
        compose("run", "--rm", "--no-deps", service, "python", "manage.py", "migrate", "--noinput")
    compose("run", "--rm", "--no-deps", "gateway", "python", "manage.py", "roles")
    compose("run", "--rm", "--no-deps", "billing", "python", "manage.py", "sync_company")
    # Profiles are mounted at runtime. Reload application processes even for a profile-only change.
    compose("up", "-d", "--wait", "--no-build", "--no-deps", "--force-recreate", *SERVICES, "campaigns")
