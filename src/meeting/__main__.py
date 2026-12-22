import argparse
import sys
from datetime import UTC, date, datetime
from pathlib import Path


def _alembic_config():
    from alembic.config import Config
    ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(Path(__file__).parent / "db" / "migrations"))
    return cfg


def _settings():
    from meeting.config import get_settings
    return get_settings()


def _sessions(settings):
    from meeting.db.engine import make_engine, session_factory
    return session_factory(make_engine(settings.database_url))


def _collector(platform: str, settings):
    from meeting.jobs import make_collector
    try:
        return make_collector(platform, settings)
    except ValueError as e:
        if str(e).startswith("지원하지 않는 플랫폼"):
            raise SystemExit(str(e))
        raise


def _run(sessions, collector, settings):
    from meeting.jobs import collect_platform
    return collect_platform(sessions, collector, settings, datetime.now(UTC))


def _run_digest(sessions, settings, *, week_start, publish: bool):
    from meeting.digest.notion import NotionPublisher
    from meeting.digest.runner import run_digest
    from meeting.llm import OpenAICompatibleClient

    publisher = None
    if publish and settings.notion_token and settings.notion_digest_database_id:
        publisher = NotionPublisher.from_settings(settings)
    elif publish:
        print("Notion 설정(MEETING_NOTION_TOKEN, MEETING_NOTION_DIGEST_DATABASE_ID)이 없어 게시를 건너뜁니다.")
    return run_digest(sessions, OpenAICompatibleClient.from_settings(settings), publisher,
                      now=datetime.now(UTC), week_start=week_start, max_chars=settings.digest_max_chars)


def _llm_eval(sessions, settings, *, models: list[str], week_start, threads: int, out: str) -> None:
    from meeting.digest.evaluate import evaluate_models
    from meeting.llm import OpenAICompatibleClient

    clients = [OpenAICompatibleClient(settings.llm_base_url, m, settings.llm_api_key, settings.llm_timeout_s,
                                      allowed_domains=settings.llm_allowed_domain_list)
               for m in models]
    for c in clients:
        c.check()  # 서버가 꺼져 있으면 여기서 멈춘다 (main에서 LLMUnavailable 처리)
    with sessions() as s:
        report = evaluate_models(s, clients, week_start=week_start, now=datetime.now(UTC),
                                 max_threads=threads, max_chars=settings.digest_max_chars)
    Path(out).write_text(report, encoding="utf-8")
    print(f"보고서를 저장했습니다: {out} (사내 대화가 담겨 있으니 커밋하거나 공유하지 마세요)")


def _digest_deps(settings, publish: bool = True):
    from meeting.digest.notion import NotionPublisher
    from meeting.llm import OpenAICompatibleClient
    publisher = None
    if publish and settings.notion_token and settings.notion_digest_database_id:
        publisher = NotionPublisher.from_settings(settings)
    return OpenAICompatibleClient.from_settings(settings), publisher


def _daily(sessions, settings):
    from meeting import jobs
    from meeting.notify import notifier_from_settings
    return jobs.daily_job(sessions, settings, now=datetime.now(UTC),
                          collector_for=lambda p: jobs.make_collector(p, settings),
                          notifier=notifier_from_settings(settings))


def _start_scheduler(sessions, settings) -> None:
    import logging

    from meeting import jobs
    from meeting.notify import notifier_from_settings
    from meeting.scheduler import build_scheduler

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    def run_daily():
        print(f"매일 작업: {_daily(sessions, settings)}", flush=True)

    def run_digest(week_start, attempt, as_of):
        llm, publisher = _digest_deps(settings)
        outcome = jobs.digest_job(sessions, settings, now=datetime.now(UTC), week_start=week_start, llm=llm,
                                  publisher=publisher, notifier=notifier_from_settings(settings),
                                  attempt=attempt, as_of=as_of)
        print(f"주간 작업: {outcome}", flush=True)
        return outcome

    from meeting.job_runs import abandon_running
    with sessions() as s:
        if n := abandon_running(s, datetime.now(UTC)):
            print(f"이전에 끝나지 않은 실행 {n}건을 '중단됨'으로 닫았습니다.", flush=True)
    sched = build_scheduler(settings, run_daily=run_daily, run_digest=run_digest,
                            alert=notifier_from_settings(settings).send)
    print(f"스케줄러 시작: 수집 {settings.schedule_collect_cron}, 주간 자료 {settings.schedule_digest_cron}"
          " (Asia/Seoul)", flush=True)
    sched.start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m meeting")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="DB 스키마를 최신으로 올린다")
    sub.add_parser("db-check", help="새 DB 서버에서 한국어 검색, 암호화, 권한이 되는지 확인한다")
    for name, help_text in (("sync-channels", "플랫폼의 공개 채널 목록을 가져온다 (새 채널은 꺼진 상태)"),
                            ("collect", "켜진 채널의 메시지를 수집한다")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("platform", choices=["slack", "discord", "notion"])
    sub.add_parser("scheduler", help="매일 수집·보관 기간 정리와 매주 주간 자료를 자동 실행한다 (한국 시간)")
    sub.add_parser("daily", help="매일 작업(수집·보관 기간 정리)을 지금 한 번 실행한다")
    p = sub.add_parser("digest", help="주간 회의 자료를 만들고 Notion에 게시한다")
    p.add_argument("--week", type=date.fromisoformat, help="주 시작 월요일 (예: 2026-12-07). 없으면 이번 주")
    p.add_argument("--no-publish", action="store_true", help="Notion에 게시하지 않고 DB에만 저장")
    p = sub.add_parser("llm-eval", help="후보 모델의 요약 결과를 비교하는 보고서를 만든다")
    p.add_argument("--models", required=True, help="쉼표로 구분한 모델 이름")
    p.add_argument("--week", type=date.fromisoformat)
    p.add_argument("--threads", type=int, default=10)
    p.add_argument("--out", required=True, help="보고서를 쓸 로컬 파일 경로")
    args = parser.parse_args(argv)

    if args.command == "migrate":
        from alembic import command
        command.upgrade(_alembic_config(), "head")
        return 0

    settings = _settings()

    if args.command == "db-check":
        from meeting.db import check
        from meeting.db.engine import make_engine
        results = check.check_database(make_engine(settings.database_url))
        for r in results:
            print(f"[{'확인' if r.ok else '실패'}] {r.name}: {r.detail}")
        return 0 if all(r.ok for r in results) else 1

    sessions = _sessions(settings)

    if args.command == "scheduler":
        _start_scheduler(sessions, settings)
        return 0

    if args.command == "daily":
        outcome = _daily(sessions, settings)
        print(f"{outcome.status}: {outcome.summary}")
        return 0 if outcome.status == "ok" else 1

    if args.command == "digest":
        from meeting.llm import LLMUnavailable
        try:
            r = _run_digest(sessions, settings, week_start=args.week, publish=not args.no_publish)
        except LLMUnavailable as e:
            print(f"{e}\n주간 자료 생성을 미룹니다.")
            return 1
        print(f"주간 자료 저장: {r.week_start} 주 (id={r.digest_id}), Notion 페이지: {(r.notion_page_id if not args.no_publish else None) or '게시 안 함'}"
              + (f", 요약 실패 스레드 {r.failed_threads}건" if r.failed_threads else ""))
        return 0

    if args.command == "llm-eval":
        from meeting.llm import LLMUnavailable
        try:
            _llm_eval(sessions, settings, models=[m.strip() for m in args.models.split(",") if m.strip()],
                      week_start=args.week, threads=args.threads, out=args.out)
        except LLMUnavailable as e:
            print(e)
            return 1
        return 0

    collector = _collector(args.platform, settings)

    if args.command == "sync-channels":
        from meeting.channels import sync_channels
        infos = collector.list_channels()
        with sessions.begin() as s:
            sync_channels(s, args.platform, infos)
        print(f"채널 {len(infos)}개 동기화 완료. 관리 화면에서 수집할 채널을 켜세요.")
        return 0

    reports = _run(sessions, collector, settings)
    for r in reports:
        status = f"ERROR {r.error}" if r.error else "ok"
        print(f"channel={r.channel_id} saved={r.saved} deleted={r.deleted} {status}")
    return 1 if any(r.error for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
