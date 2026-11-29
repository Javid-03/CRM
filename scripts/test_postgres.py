"""Exercise the workflow against PostgreSQL in a disposable Compose project."""

import os
import secrets
import subprocess
import uuid

from workspace import LINKS, ROOT, SERVICES, key_name

if __name__ == "__main__":
    project = "foundry-test-" + uuid.uuid4().hex[:12]
    names = [
        "POSTGRES_PASSWORD",
        "SECRET_KEY",
        *(s.upper() + "_PASSWORD" for s in SERVICES),
        *(s.upper() + "_KEY" for s in SERVICES[1:]),
        *(key_name(*p) for p in LINKS),
    ]
    env = {**os.environ, **{name: secrets.token_urlsafe(48) for name in names}}
    env["APP_IMAGE"] = "foundry-workspace:test"

    def compose(*args):
        subprocess.run(["docker", "compose", "--project-name", project, *args], cwd=ROOT, env=env, check=True)

    compose("build", "gateway")
    try:
        compose("up", "-d", "--wait", "db")
        credentials = [arg for service in SERVICES for arg in ("-e", service.upper() + "_PASSWORD")]
        compose(
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "-e",
            "WORKFLOW_POSTGRES=1",
            *credentials,
            "gateway",
            "python",
            "tests/test_workflow.py",
        )
    finally:
        compose("down", "--volumes")
