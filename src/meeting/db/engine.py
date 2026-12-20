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
    # hide_parameters: DB 오류 문장에 메시지 본문(SQL 파라미터)이 실려 알림·로그로 새지 않게 한다
    return create_engine(u, pool_pre_ping=True, hide_parameters=True)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
