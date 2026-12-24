import pytest
from sqlalchemy.engine import make_url

from meeting.config import Settings


def test_web_login_defaults_and_public_url(monkeypatch):
    for key in ("MEETING_SLACK_CLIENT_ID", "MEETING_SLACK_CLIENT_SECRET",
                "MEETING_SESSION_SECRET", "MEETING_PUBLIC_URL"):
        monkeypatch.delenv(key, raising=False)
    s = Settings(db_host="mysql", _env_file=None)
    assert s.slack_client_id == s.slack_client_secret == s.session_secret == s.public_url == ""
    s = Settings(db_host="mysql", public_url="https://example.org/", _env_file=None)
    assert s.public_url == "https://example.org"


@pytest.fixture(autouse=True)
def _no_db_env(monkeypatch):
    for k in ("MEETING_DATABASE_URL", "MEETING_DB_HOST", "MEETING_DB_USER", "MEETING_DB_PASSWORD",
              "MEETING_DB_REQUIRE_TLS", "MEETING_DB_SSL_CA"):
        monkeypatch.delenv(k, raising=False)


def test_db_url_built_from_parts_with_symbols():
    s = Settings(db_host="mysql", db_user="meeting", db_password="p@ss/w#rd:1", _env_file=None)
    url = make_url(s.database_url)
    assert url.password == "p@ss/w#rd:1" and url.host == "mysql" and url.port == 3306
    assert url.username == "meeting" and url.database == "meeting"
    assert url.query["charset"] == "utf8mb4" and url.drivername == "mysql+pymysql"


def test_database_url_wins_over_parts():
    given = "mysql+pymysql://root:root@127.0.0.1:3306/x?charset=utf8mb4"
    s = Settings(database_url=given, db_host="mysql", db_password="z", _env_file=None)
    assert s.database_url == given


def test_missing_db_settings_is_a_clear_error():
    with pytest.raises(ValueError, match="MEETING_DATABASE_URL 또는 MEETING_DB_HOST"):
        Settings(_env_file=None)


# --- DB 연결 암호화 ---
def test_require_tls_is_added_to_url():
    s = Settings(db_host="10.0.1.5", db_user="meeting", db_password="p@ss", db_require_tls=True, _env_file=None)
    url = make_url(s.database_url)
    assert url.query["require_tls"] == "1" and "ssl_ca" not in url.query and url.password == "p@ss"


def test_require_tls_applies_to_explicit_database_url():
    s = Settings(database_url="mysql+pymysql://u:p%40@h/x?charset=utf8mb4", db_require_tls=True,
                 db_ssl_ca="/etc/ca.pem", _env_file=None)
    url = make_url(s.database_url)
    assert dict(url.query) == {"charset": "utf8mb4", "require_tls": "1", "ssl_ca": "/etc/ca.pem",
                               "ssl_check_hostname": "false"}
    assert url.password == "p@"
