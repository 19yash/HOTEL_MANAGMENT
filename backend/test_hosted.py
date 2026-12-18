from uuid import UUID
import pytest
from sqlalchemy import create_engine
import httpx
import main
import db
import hosted


@pytest.fixture
def hosted_config(monkeypatch, tmp_path):
    for idx, key in enumerate(["MANAGER_UUID", "QA_UUID", "KIT_UUID"], 1):
        monkeypatch.setenv(key, str(UUID(int=idx)))
    monkeypatch.setenv("SUPABASE_URL", "https://sample.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_example")
    monkeypatch.setattr(db, "hosted", True)
    monkeypatch.setattr(main, "local", False)
    engine = create_engine("sqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setattr(db, "engine", engine)
    db.meta.create_all(engine)
    with engine.begin() as c:
        db.seed(c)
        c.execute(db.users.update().values(auth_id=None))
        yield c


def test_hosted_identity(hosted_config, monkeypatch):
    c = hosted_config
    with pytest.raises(main.HTTPException):
        main.identity(c, "Demo manager_001")
    for idx, role in enumerate(["MANAGER", "QA", "KIT", "NONE"], 1):

        def user(url, headers):
            assert headers["Authorization"] == "Bearer unit-test"
            return httpx.Response(200, json={"id": str(UUID(int=idx))})

        monkeypatch.setattr(main.httpx, "get", user)
        if idx == 4:
            with pytest.raises(main.HTTPException):
                main.identity(c, "Bearer unit-test")
        else:
            assert db.role(c, 1, main.identity(c, "Bearer unit-test").sender) == role
    assert set(main.config()) == {"demo", "url", "anon"}
    assert not main.config()["demo"]


def test_cloud_guards(hosted_config, monkeypatch):
    monkeypatch.setenv("LOCAL_DEMO", "true")
    with pytest.raises(RuntimeError):
        hosted.validate()
    monkeypatch.setenv("MANAGER_UUID", str(UUID(int=2)))
    with pytest.raises(RuntimeError):
        hosted.role_map()


def test_worker_schedule(hosted_config, monkeypatch):
    c = hosted_config
    bg = main.BackgroundTasks()
    form = main.Incoming(
        hotel_id="hotel_001",
        external_message_id="a",
        sender_external_id="dev_001",
        message="Sample",
        occurred_at="2027-02-09T16:00:00+05:30",
    )
    message = main.receive(c, 1, form, bg)
    assert db.one(c, db.messages, id=message["id"]).state == "PENDING"
    assert bg.tasks[0].func == hosted.wake.set
