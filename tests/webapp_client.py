import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from meeting.config import Settings
from meeting.db.tables import access_log, people
from meeting.webapp.server import create_app


def prod_settings(**settings) -> Settings:
    values = dict(env="prod", db_host="mysql", slack_team_id="T123", admin_emails=frozenset(),
                  slack_client_id="client", slack_client_secret="secret",
                  session_secret="s" * 32, public_url="https://example.org/")
    return Settings(_env_file=None, **(values | settings))


def make_client(sessions, email: str | None, **settings) -> TestClient:
    settings.setdefault("admin_emails", frozenset())
    config = Settings(_env_file=None, db_host="mysql", env="dev", dev_login_email=email, **settings)
    return TestClient(create_app(config, sessions), headers={"X-Meeting-Request": "1"})


@pytest.fixture
def viewer_id(session):
    result = session.execute(insert(people).values(email="viewer@x.com", name="Viewer", role="viewer"))
    session.commit()
    return result.inserted_primary_key[0]


@pytest.fixture
def viewer_client(sessions, viewer_id):
    return make_client(sessions, "viewer@x.com")


def last_log(session) -> tuple[str, dict]:
    row = session.execute(select(access_log.c.action, access_log.c.params)
                          .order_by(access_log.c.id.desc()).limit(1)).one()
    return row.action, row.params
