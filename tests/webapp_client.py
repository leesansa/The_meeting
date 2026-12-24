from fastapi.testclient import TestClient

from meeting.config import Settings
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
