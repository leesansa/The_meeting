"""새 DB 서버 점검: 마이그레이션 전에 이 시스템이 쓰는 기능이 되는지 확인한다."""
from dataclasses import dataclass

from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

MIN_VERSION = (8, 0)
TABLE = "_meeting_check"


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def _reason(e: DBAPIError) -> str:
    """서버가 준 오류 문장만 (SQL과 접속 주소는 빼고)."""
    return str(e.orig)


def _korean_search(c) -> CheckResult:
    name = "한국어 검색"
    try:
        c.execute(text(f"ALTER TABLE {TABLE} ADD FULLTEXT KEY ft_body (body) WITH PARSER ngram"))
        c.execute(text(f"INSERT INTO {TABLE} (body) VALUES ('내일 배포일정 공유'), ('점심 메뉴')"))
        c.commit()  # 전문 검색은 커밋된 행만 찾는다
        found = c.scalars(text(
            f"SELECT body FROM {TABLE} WHERE MATCH(body) AGAINST ('\"배포\"' IN BOOLEAN MODE)")).all()
    except DBAPIError as e:
        return CheckResult(name, False, f"ngram 검색 실패: {_reason(e)}. 이 DB에서는 한국어 검색을 쓸 수 없습니다")
    if found != ["내일 배포일정 공유"]:
        return CheckResult(name, False, f"ngram 검색 결과가 다릅니다({len(found)}건). "
                                        "이 DB에서는 한국어 검색을 쓸 수 없습니다")
    return CheckResult(name, True, "ngram으로 단어 일부를 찾았습니다")


def check_database(engine: Engine) -> list[CheckResult]:
    """접속 → 암호화 → 테이블 만들기 → 한국어 검색. 앞 단계가 안 되면 뒤는 확인하지 않는다.
    암호화는 뒤 단계에 영향을 주지 않으므로 실패해도 계속한다."""
    out: list[CheckResult] = []
    try:
        with engine.connect() as c:
            version = c.scalar(text("SELECT VERSION()"))
            numbers = tuple(int(n) for n in version.split("-")[0].split(".")[:2])
            if numbers < MIN_VERSION:
                need = ".".join(map(str, MIN_VERSION))
                return [CheckResult("접속", False, f"MySQL {version}: {need} 이상이 필요합니다")]
            out.append(CheckResult("접속", True, f"MySQL {version}"))

            cipher = c.execute(text("SHOW STATUS LIKE 'Ssl_cipher'")).one()[1]
            out.append(CheckResult("암호화", bool(cipher), cipher or
                                   "암호화되지 않은 접속입니다. MEETING_DB_REQUIRE_TLS=true를 설정하세요"))
            try:
                c.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))  # 이전 점검이 도중에 끊긴 경우
                c.execute(text(f"CREATE TABLE {TABLE} (id INT AUTO_INCREMENT PRIMARY KEY, body TEXT)"
                               " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"))
            except DBAPIError as e:
                return [*out, CheckResult("테이블 만들기", False, _reason(e))]
            out.append(CheckResult("테이블 만들기", True, "만들고 지울 수 있습니다"))
            try:
                out.append(_korean_search(c))
            finally:
                c.rollback()
                c.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))
    except DBAPIError as e:
        return [*out, CheckResult("접속", False, _reason(e))]
    return out
