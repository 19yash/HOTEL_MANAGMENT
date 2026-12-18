"""Run with backend/.venv/bin/python deploy/cloud_run.py [--deploy --sync-secrets]."""

import argparse
import httpx
import time
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import UUID
from urllib.parse import urlsplit
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ("DATABASE_URL", "GEMINI_API_KEY", "WEBHOOK_SECRET")
PUBLIC = (
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "AI_MODEL",
    "QA_SENDER_ID",
    "KIT_SENDER_ID",
    "MANAGER_SENDER_ID",
)
ROLES = ("MANAGER_UUID", "QA_UUID", "KIT_UUID")


def settings():
    values = {
        **dotenv_values(ROOT / "backend/.env", interpolate=False),
        **dotenv_values(ROOT / "deploy/.env", interpolate=False),
    }
    return {
        k: (os.getenv(k) or values.get(k) or "").strip()
        for k in (*PUBLIC, *ROLES, *SECRETS, "GCP_PROJECT", "GCP_REGION")
    }


def preflight(env):
    errors = []
    for key in (*PUBLIC, *ROLES, *SECRETS, "GCP_PROJECT", "GCP_REGION"):
        if not env[key]:
            errors.append("Missing " + key)
    if env["GCP_PROJECT"] and not re.fullmatch(
        "[a-z][a-z0-9-]{4,28}[a-z0-9]", env["GCP_PROJECT"]
    ):
        errors.append("Invalid project ID")
    if not re.fullmatch("https://[a-z0-9-]+[.]supabase[.]co", env["SUPABASE_URL"]):
        errors.append("Use the HTTPS Supabase project URL")
    if not env["SUPABASE_ANON_KEY"].startswith("sb_publishable_"):
        errors.append("Use the Supabase publishable key")
    if not env["DATABASE_URL"].startswith(("postgresql://", "postgresql+psycopg://")):
        errors.append("Use a PostgreSQL connection URI")
    if len(env["WEBHOOK_SECRET"]) < 32:
        errors.append(
            "Use a random WEBHOOK_SECRET of at least 32 characters in deploy/.env"
        )
    ids = set()
    for key in ROLES:
        if env[key]:
            try:
                ids.add(UUID(env[key]))
            except ValueError:
                errors.append("Invalid Supabase Auth UUID in " + key)
    if all(env[k] for k in ROLES) and len(ids) != 3:
        errors.append("Use different accounts for each role")
    if len({env[k] for k in PUBLIC if k.endswith("_SENDER_ID")}) != 3:
        errors.append("Sender IDs must be distinct")
    return errors


def gcloud_path():
    path = os.getenv("GCLOUD") or shutil.which("gcloud")
    if (
        path == "/snap/bin/gcloud"
        and Path("/snap/google-cloud-cli/current/bin/gcloud").is_file()
    ):
        return "/snap/google-cloud-cli/current/bin/gcloud"
    return path


def verify_routes(web, api):
    for attempt in range(18):
        try:
            with httpx.Client(timeout=20) as client:
                health = client.get(web + "/")
                cfg = client.get(web + "/api/config")
                denied = client.get(
                    web + "/api/hotels", headers={"Authorization": "Demo manager_001"}
                )
                direct = client.get(api + "/api/config")
                if (
                    health.status_code == 200
                    and 'id="root"' in health.text
                    and cfg.status_code == 200
                    and cfg.json().get("demo") is False
                    and denied.status_code in (401, 403)
                    and direct.status_code in (401, 403)
                ):
                    print("Verified proxy, private API and disabled demo access.")
                    return
                print(
                    "Waiting for routes and IAM:",
                    health.status_code,
                    cfg.status_code,
                    denied.status_code,
                    direct.status_code,
                )
        except (httpx.HTTPError, ValueError):
            print("Waiting for Cloud Run endpoints")
        if attempt < 17:
            time.sleep(5)
    raise SystemExit(
        "Post-deploy check failed. Inspect lyor-api and lyor-web in Cloud Run before sharing the URL."
    )


def deploy(env, sync):
    project, region = env["GCP_PROJECT"], env["GCP_REGION"]

    def gc(*args, stdin=None, optional=False):
        result = subprocess.run(
            [gcloud_path(), "--quiet", "--project=" + project, *args],
            input=stdin,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL if optional else None,
            cwd=ROOT,
        )
        if result.returncode and not optional:
            raise SystemExit("gcloud failed at " + " ".join(args[:2]))
        return result.stdout.strip() if result.returncode == 0 else None

    if not gc("auth", "list", "--filter=status:ACTIVE", "--format=value(account)"):
        raise SystemExit("Run gcloud auth login first")
    gc(
        "services",
        "enable",
        *[
            x + ".googleapis.com"
            for x in ("run", "cloudbuild", "artifactregistry", "secretmanager", "iam")
        ],
    )
    registry = f"{region}-docker.pkg.dev/{project}/lyor"
    if (
        gc(
            "artifacts",
            "repositories",
            "describe",
            "lyor",
            "--location=" + region,
            optional=True,
        )
        is None
    ):
        gc(
            "artifacts",
            "repositories",
            "create",
            "lyor",
            "--repository-format=docker",
            "--location=" + region,
        )

    def account(name):
        address = f"{name}@{project}.iam.gserviceaccount.com"
        if gc("iam", "service-accounts", "describe", address, optional=True) is None:
            gc("iam", "service-accounts", "create", name)
        return address

    api, web = account("lyor-api"), account("lyor-web")
    secrets = []
    for key in SECRETS:
        name = "lyor-" + key.lower().replace("_", "-")
        if sync:
            if gc("secrets", "describe", name, optional=True) is None:
                gc("secrets", "create", name, "--replication-policy=automatic")
            version = gc(
                "secrets",
                "versions",
                "add",
                name,
                "--data-file=-",
                "--format=value(name)",
                stdin=env[key],
            ).split("/")[-1]
        else:
            version = gc(
                "secrets",
                "versions",
                "describe",
                "latest",
                "--secret=" + name,
                "--format=value(name)",
            ).split("/")[-1]
        if not version.isdigit():
            raise SystemExit("Expected a numeric secret version for " + key)
        gc(
            "secrets",
            "add-iam-policy-binding",
            name,
            "--member=serviceAccount:" + api,
            "--role=roles/secretmanager.secretAccessor",
        )
        secrets.append(f"{key}={name}:{version}")
    # Stage only runtime sources, even if a local ignore file has been edited.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for file in (
            "cloudbuild.yaml",
            ".dockerignore",
            "backend/Dockerfile",
            "backend/uv.lock",
            "backend/pyproject.toml",
            "frontend/Dockerfile",
            "frontend/package.json",
            "frontend/package-lock.json",
            "frontend/index.html",
            "frontend/tsconfig.json",
            "frontend/vite.config.ts",
            "frontend/src/main.tsx",
            "frontend/src/style.css",
            "frontend/nginx/start.sh",
            "frontend/nginx/nginx.conf.template",
            "frontend/nginx/identity.js",
            *(
                f"backend/{m}.py"
                for m in ("main", "domain", "db", "provider", "sop", "hosted")
            ),
        ):
            (stage / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / file, stage / file)
        build = gc(
            "builds",
            "submit",
            tmp,
            "--config=cloudbuild.yaml",
            "--substitutions=_REPO=" + registry,
            "--format=value(id)",
            "--suppress-logs",
        ).splitlines()[-1]
        if not re.fullmatch("[0-9a-f-]{36}", build):
            raise SystemExit("No Cloud Build ID returned")
        common = [
            "--region=" + region,
            "--port=8080",
            "--cpu=1",
            "--max=3",
            "--timeout=120",
            "--ingress=all",
        ]
        cfg = {k: env[k] for k in PUBLIC + ROLES}
        cfg.update(LOCAL_DEMO="false", LYOR_HOSTED="true", AI_PROVIDER="gemini")
        envfile = stage / "runtime.yaml"
        envfile.write_text(json.dumps(cfg))
        gc(
            "run",
            "deploy",
            "lyor-api",
            *common,
            "--image=" + registry + "/api:" + build,
            "--memory=1Gi",
            "--no-allow-unauthenticated",
            "--invoker-iam-check",
            "--min=1",
            "--no-cpu-throttling",
            "--concurrency=6",
            "--service-account=" + api,
            "--env-vars-file=" + str(envfile),
            "--set-secrets=" + ",".join(secrets),
        )
        gc(
            "run",
            "services",
            "add-iam-policy-binding",
            "lyor-api",
            "--region=" + region,
            "--member=serviceAccount:" + web,
            "--role=roles/run.invoker",
        )

        def origin(name):
            return gc(
                "run",
                "services",
                "describe",
                name,
                "--region=" + region,
                "--format=value(status.url)",
            )

        host = urlsplit(origin("lyor-api")).hostname
        if not host or not host.endswith(".run.app"):
            raise SystemExit("Expected default Cloud Run API URL")
        gc(
            "run",
            "deploy",
            "lyor-web",
            *common,
            "--image=" + registry + "/web:" + build,
            "--memory=512Mi",
            "--min=0",
            "--cpu-throttling",
            "--allow-unauthenticated",
            "--service-account=" + web,
            "--set-env-vars=API_HOST=" + host,
        )
        web_url = origin("lyor-web")
        verify_routes(web_url, "https://" + host)
        print("Dashboard", web_url)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--deploy", action="store_true")
    p.add_argument(
        "--sync-secrets",
        action="store_true",
        help="Upload new versions of the three runtime secrets",
    )
    args = p.parse_args()
    env = settings()
    errors = preflight(env)
    if not gcloud_path():
        errors.append("Install Google Cloud CLI")
    if errors:
        sys.exit("\n".join(errors))
    if args.deploy:
        deploy(env, args.sync_secrets)
    else:
        print("Configuration valid. No cloud resources changed.")
