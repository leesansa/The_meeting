from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

REQUIRED_CHARSET = "utf8mb4"


def make_engine(url: str) -> Engine:
    """MySQL 엔진을 만든다. 접속 문자셋은 반드시 utf8mb4여야 한다.

    접속 문자셋이 latin1이면 한글이 깨진 채 저장되고 검색이 틀어진다(설계 검증 때 확인).
    """
    u = make_url(url)
    charset = u.query.get("charset")
    if charset is None:
        u = u.update_query_dict({"charset": REQUIRED_CHARSET})
    elif charset != REQUIRED_CHARSET:
        raise ValueError(f"charset must be {REQUIRED_CHARSET}, got {charset!r}")
    # require_tls는 우리 설정이라 떼어 낸다. ssl_* 옵션은 SQLAlchemy가 드라이버로 넘기고, 그때도 암호화가 강제된다.
    # ssl 인자가 하나도 없으면 PyMySQL은 서버가 TLS를 지원하지 않을 때 평문으로 접속한다.
    require_tls = u.query.get("require_tls")
    if require_tls not in (None, "1"):
        raise ValueError("DB 주소의 require_tls는 1만 쓸 수 있습니다")
    u = u.difference_update_query(["require_tls"])
    connect_args = {}
    if require_tls and not any(k.startswith("ssl_") for k in u.query):
        connect_args["ssl"] = {"verify_mode": "none"}
    # hide_parameters: DB 오류 문장에 메시지 본문(SQL 파라미터)이 실려 알림·로그로 새지 않게 한다
    return create_engine(u, pool_pre_ping=True, hide_parameters=True, connect_args=connect_args)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
