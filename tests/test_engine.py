import pytest
from sqlalchemy import insert, select

from meeting.db.engine import make_engine
from meeting.db.tables import people


def test_make_engine_adds_utf8mb4_when_missing():
    e = make_engine("mysql+pymysql://u:p@h/db")
    assert e.url.query["charset"] == "utf8mb4"


def test_make_engine_rejects_other_charset():
    with pytest.raises(ValueError, match="utf8mb4"):
        make_engine("mysql+pymysql://u:p@h/db?charset=latin1")


def test_korean_and_emoji_round_trip(session):
    session.execute(insert(people).values(email="kim@x.com", name="김민수 🚀"))
    assert session.scalar(select(people.c.name)) == "김민수 🚀"


def test_messages_has_ngram_fulltext(engine):
    with engine.connect() as c:
        ddl = c.exec_driver_sql("SHOW CREATE TABLE messages").one()[1]
    assert "WITH PARSER `ngram`" in ddl and "utf8mb4" in ddl
