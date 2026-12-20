import argparse
import sys
from pathlib import Path


def _alembic_config():
    from alembic.config import Config
    ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(Path(__file__).parent / "db" / "migrations"))
    return cfg


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m meeting")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="DB 스키마를 최신으로 올린다")
    args = parser.parse_args(argv)

    if args.command == "migrate":
        from alembic import command
        command.upgrade(_alembic_config(), "head")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
