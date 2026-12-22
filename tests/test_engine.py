import socket
import struct
import threading

import pytest
from sqlalchemy import event, insert, select
from sqlalchemy.exc import OperationalError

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


# --- DB 연결 암호화 ---
BASE = "mysql+pymysql://u:p@h/db?charset=utf8mb4"


def _connect_args(url):
    """실제로 접속하지 않고 드라이버에 넘어가는 인자만 본다."""
    e, seen = make_engine(url), {}

    @event.listens_for(e, "do_connect")
    def grab(dialect, rec, cargs, cparams):
        seen.update(cparams)
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError, match="stop"):
        e.connect()
    return seen


def test_engine_without_tls_settings_keeps_connect_args_empty():
    args = _connect_args(BASE)
    assert "ssl" not in args and "require_tls" not in args


def test_engine_require_tls_passes_ssl_dict():
    args = _connect_args(BASE + "&require_tls=1")
    assert args["ssl"] == {"verify_mode": "none"} and "require_tls" not in args


def test_engine_ssl_ca_verifies_certificate():
    args = _connect_args(BASE + "&require_tls=1&ssl_ca=/etc/ca.pem&ssl_check_hostname=false")
    assert args["ssl"] == {"ca": "/etc/ca.pem", "check_hostname": False}


def test_require_tls_connects_encrypted(engine):
    e = make_engine(engine.url.update_query_dict({"require_tls": "1"}).render_as_string(hide_password=False))
    with e.connect() as c:
        assert c.exec_driver_sql("SHOW STATUS LIKE 'Ssl_cipher'").one()[1]
    e.dispose()


@pytest.fixture
def plaintext_server():
    """TLS를 지원하지 않는다고 알리는 MySQL 서버 흉내. 클라이언트가 보낸 바이트를 기록한다."""
    caps = 0x1 | 0x200 | 0x8000 | 0x80000  # LONG_PASSWORD, PROTOCOL_41, SECURE_CONNECTION, PLUGIN_AUTH (SSL 없음)
    body = (b"\x0a8.4.0\x00" + struct.pack("<I", 1) + b"a" * 8 + b"\x00" + struct.pack("<H", caps & 0xFFFF)
            + b"\xff" + struct.pack("<H", 2) + struct.pack("<H", caps >> 16) + b"\x15" + b"\x00" * 10
            + b"b" * 12 + b"\x00" + b"mysql_native_password\x00")
    srv = socket.create_server(("127.0.0.1", 0))
    received = []

    def serve():
        conn, _ = srv.accept()
        with conn:
            conn.settimeout(3)
            conn.sendall(struct.pack("<I", len(body))[:3] + b"\x00" + body)
            try:
                received.append(conn.recv(4096))
            except OSError:
                received.append(b"")

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    yield srv.getsockname()[1], received, t
    srv.close()


def test_require_tls_refuses_plaintext_server(plaintext_server):
    port, received, thread = plaintext_server
    e = make_engine(f"mysql+pymysql://u:secret@127.0.0.1:{port}/db?require_tls=1")
    with pytest.raises(OperationalError, match="SSL is required"):
        e.connect()
    thread.join(5)
    assert received == [b""]  # 계정 정보를 평문으로 보내지 않았다


def test_handwritten_ssl_options_are_kept():
    args = _connect_args(BASE + "&ssl_ca=/ca&ssl_cert=/cert&ssl_key=/key&ssl_check_hostname=true")
    assert args["ssl"] == {"ca": "/ca", "cert": "/cert", "key": "/key", "check_hostname": True}


@pytest.mark.parametrize("value", ["true", "yes", "0"])
def test_unknown_require_tls_value_is_refused(value):
    with pytest.raises(ValueError, match="require_tls"):
        make_engine(BASE + f"&require_tls={value}")
