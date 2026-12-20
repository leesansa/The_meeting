import pytest
from sqlalchemy.engine import make_url

from meeting.config import Settings


@pytest.fixture(autouse=True)
def _no_db_env(monkeypatch):
    for k in ("MEETING_DATABASE_URL", "MEETING_DB_HOST", "MEETING_DB_USER", "MEETING_DB_PASSWORD"):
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
