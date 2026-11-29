"""Build images, migrate each database once, and launch the Compose deployment."""

import subprocess

from workspace import ROOT, SERVICES, init_env


def compose(*args):
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True)


if __name__ == "__main__":
    init_env()
    compose("build", "gateway")
    compose("up", "-d", "--wait", "db")
    for service in SERVICES:
        compose("run", "--rm", "--no-deps", service, "python", "manage.py", "migrate", "--noinput")
    compose("run", "--rm", "--no-deps", "gateway", "python", "manage.py", "roles")
    compose("up", "-d", "--wait", "--no-build")
