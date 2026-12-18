"""Exercise deployment orchestration without contacting Google or loading real keys."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import cloud_run as cr


def test_deploy_offline(monkeypatch):
    env = {k: str(uuid4()) for k in cr.PUBLIC + cr.ROLES + cr.SECRETS}
    env.update(
        GCP_PROJECT="lyor-example",
        GCP_REGION="asia-south1",
        DATABASE_URL="postgresql://user:example@localhost/postgres",
        SUPABASE_ANON_KEY="sb_publishable_test",
        SUPABASE_URL="https://example.supabase.co",
    )
    assert not cr.preflight(env)
    calls = []

    def mock(cmd, **kwargs):
        args = cmd[3:]
        calls.append(args)
        assert all(env[key] not in str(cmd) for key in cr.SECRETS)
        out = ""
        if args[:2] == ["auth", "list"]:
            out = "demo"
        if args[:3] == ["secrets", "versions", "add"]:
            assert kwargs["input"] in [env[k] for k in cr.SECRETS]
            out = "projects/1/secrets/key/versions/1"
        if args[:2] == ["builds", "submit"]:
            files = [
                str(x.relative_to(args[2]))
                for x in Path(args[2]).rglob("*")
                if x.is_file()
            ]
            assert (
                "backend/hosted.py" in files and "frontend/nginx/identity.js" in files
            )
            assert not any(".env" in x or ".db" in x or "data/" in x for x in files)
            out = str(uuid4())
        if args[:3] == ["run", "services", "describe"]:
            out = "https://" + args[3] + ".run.app"
        return SimpleNamespace(returncode=0, stdout=out)

    monkeypatch.setattr(cr.subprocess, "run", mock)
    verified = []
    monkeypatch.setattr(
        cr, "verify_routes", lambda web, api: verified.append((web, api))
    )
    cr.deploy(env, True)
    assert verified == [("https://lyor-web.run.app", "https://lyor-api.run.app")]
    api, web = [args for args in calls if args[:2] == ["run", "deploy"]]
    assert "--no-allow-unauthenticated" in api and "--allow-unauthenticated" in web
    assert "--set-env-vars=API_HOST=lyor-api.run.app" in web
