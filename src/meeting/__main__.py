import argparse
import sys
from datetime import UTC, datetime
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
    if platform == "slack":
        from meeting.collectors.slack import SlackCollector
        return SlackCollector.from_settings(settings)
    raise SystemExit(f"지원하지 않는 플랫폼: {platform}")


def _run(sessions, collector, settings):
    from meeting.runner import run_collection
    return run_collection(
        sessions, collector, now=datetime.now(UTC), rescan_days=settings.rescan_days,
        initial_backfill_days=settings.initial_backfill_days,
        thread_followup_days=settings.thread_followup_days,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m meeting")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="DB 스키마를 최신으로 올린다")
    for name, help_text in (("sync-channels", "플랫폼의 공개 채널 목록을 가져온다 (새 채널은 꺼진 상태)"),
                            ("collect", "켜진 채널의 메시지를 수집한다")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("platform", choices=["slack"])
    args = parser.parse_args(argv)

    if args.command == "migrate":
        from alembic import command
        command.upgrade(_alembic_config(), "head")
        return 0

    settings = _settings()
    sessions = _sessions(settings)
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
