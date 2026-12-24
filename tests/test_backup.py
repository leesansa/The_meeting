"""deploy/backup.sh와 백업 점검."""
import gzip
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, insert, select, text

from meeting import jobs
from meeting.backup_check import backup_problem
from meeting.config import Settings
from meeting.db.tables import people
from tests.conftest import ROOT, TEST_URL, temporary_database
from tests.test_jobs import BASE, NOW, Recorder

SCRIPT = ROOT / "deploy/backup.sh"
PASSWORDS = ["p\"a'ss #1\\n$x", 'a"b#c']
needs_client = pytest.mark.skipif(not shutil.which("mysqldump"), reason="mysqldump 없음")


def _run(directory: Path, *, user="u", password="secret-pw", host="127.0.0.1", port=3306, name="x", path=None, keep="14"):
    env = {"PATH": f"{path}{os.pathsep}{os.environ['PATH']}" if path else os.environ["PATH"],
           "TMPDIR": directory.parent.as_posix(), "BACKUP_DIR": directory.as_posix(),
           "BACKUP_KEEP_DAYS": keep, "MEETING_DB_HOST": host, "MEETING_DB_PORT": str(port),
           "MEETING_DB_USER": user, "MEETING_DB_PASSWORD": password, "MEETING_DB_NAME": name}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


def _fake_dump(tmp_path: Path, body: str) -> Path:
    d = tmp_path / "bin"
    d.mkdir()
    f = d / "mysqldump"
    f.write_text("#!/bin/bash\n" + body, newline="\n")
    f.chmod(0o755)
    return d


def _old_backup(directory: Path, days: int, name="meeting-20260101-000000.sql.gz") -> Path:
    directory.mkdir(exist_ok=True)
    f = directory / name
    f.write_bytes(b"old")
    t = (datetime.now(UTC) - timedelta(days=days)).timestamp()
    os.utime(f, (t, t))
    return f


OK_DUMP = 'echo "CREATE TABLE t (i INT);"\necho "-- Dump completed on 2026-12-22"\n'


@needs_client
@pytest.mark.parametrize("password", PASSWORDS)
def test_backup_restores_into_empty_database(engine, session, tmp_path, password):
    session.execute(insert(people).values(email="kim@x.com", name="김민수 🚀"))
    session.commit()
    u = engine.url
    account = f"bk_{u.database[-12:]}"
    with engine.connect() as c:  # 안내서의 앱 계정과 같은 권한만 준다
        c.execute(text(f"CREATE USER '{account}'@'%' IDENTIFIED BY :p REQUIRE SSL"), {"p": password})
    try:
        with engine.connect() as c:
            c.execute(text(f"GRANT ALL PRIVILEGES ON `{u.database}`.* TO '{account}'@'%'"))
        r = _run(tmp_path, user=account, password=password, host=u.host, port=u.port, name=u.database)
    finally:
        with engine.connect() as c:
            c.execute(text(f"DROP USER '{account}'@'%'"))
    assert r.returncode == 0, r.stderr
    [f] = tmp_path.iterdir()
    if os.name == "posix":  # Windows의 st_mode에는 사용자별 권한이 없다.
        assert f.stat().st_mode & 0o777 == 0o600
    with temporary_database(TEST_URL) as target:
        subprocess.run(["mysql", f"-h{u.host}", f"-P{u.port}", f"-u{u.username}", target.database],
                       input=gzip.decompress(f.read_bytes()), env={**os.environ, "MYSQL_PWD": u.password},
                       check=True, capture_output=True)
        e = create_engine(target)
        with e.connect() as c:
            assert c.scalar(select(people.c.name)) == "김민수 🚀"
        e.dispose()


@needs_client
def test_failed_dump_leaves_no_file_and_keeps_old_backups(engine, tmp_path):
    old = _old_backup(tmp_path, 90)
    r = _run(tmp_path, user="nobody", password="wrong-pw", host=engine.url.host, port=engine.url.port)
    assert r.returncode == 1 and list(tmp_path.iterdir()) == [old]
    assert "wrong-pw" not in r.stdout + r.stderr


@pytest.mark.parametrize("body", ['echo "INSERT INTO t VALUES (1"\n', OK_DUMP + "exit 3\n"])
def test_truncated_or_failed_dump_is_rejected(tmp_path, body):
    out = tmp_path / "out"
    old = _old_backup(out, 90)
    r = _run(out, path=_fake_dump(tmp_path, body))
    assert r.returncode == 1 and list(out.iterdir()) == [old]


def test_old_backups_removed_only_after_success(tmp_path):
    out = tmp_path / "out"
    old = _old_backup(out, 15)
    recent = _old_backup(out, 13, "meeting-20260102-000000.sql.gz")
    other = _old_backup(out, 90, "keep-me.txt")
    r = _run(out, path=_fake_dump(tmp_path, OK_DUMP))
    assert r.returncode == 0, r.stderr
    assert not old.exists() and recent.exists() and other.exists()
    assert len(list(out.glob("meeting-*.sql.gz"))) == 2


def test_password_not_in_process_arguments(tmp_path):
    log = tmp_path / "args"
    (tmp_path / "out").mkdir()
    body = ('{\nprintf "%s\\n" "$@"\nf="${1#--defaults-extra-file=}"\nstat -c %a "$f"\nbasename "$f"\n'
            f'}} > "{log.as_posix()}"\n')
    r = _run(tmp_path / "out", path=_fake_dump(tmp_path, body + OK_DUMP))
    assert r.returncode == 0, r.stderr
    lines = log.read_text().splitlines()
    assert "secret-pw" not in log.read_text() and lines[-2] == "600"
    assert "--ssl-mode=REQUIRED" in lines
    assert not (tmp_path / lines[-1]).exists()  # 임시 옵션 파일은 지운다


def test_bad_keep_days_is_refused_before_dump(tmp_path):
    out = tmp_path / "out"
    old = _old_backup(out, 90)
    r = _run(out, path=_fake_dump(tmp_path, OK_DUMP), keep="abc")
    assert r.returncode == 1 and list(out.iterdir()) == [old]


def test_backup_problem_missing_stale_fresh(tmp_path):
    now = datetime.now(UTC)
    assert "없습니다" in backup_problem(str(tmp_path / "nowhere"), now)
    assert "없습니다" in backup_problem(str(tmp_path), now)
    _old_backup(tmp_path, 3)
    assert "24시간" in backup_problem(str(tmp_path), now)
    _old_backup(tmp_path, 0, "meeting-20261222-023000.sql.gz")
    assert backup_problem(str(tmp_path), now) is None


def test_daily_job_warns_when_backup_is_stale(sessions, tmp_path):
    note = Recorder()
    out = jobs.daily_job(sessions, Settings(**BASE, backup_dir=str(tmp_path)), now=NOW,
                         collector_for=lambda p: None, notifier=note)
    assert out.status == "warning" and "백업" in note.texts[-1]


def test_daily_job_ignores_backup_when_not_configured(sessions):
    out = jobs.daily_job(sessions, Settings(**BASE), now=NOW, collector_for=lambda p: None, notifier=Recorder())
    assert out.status == "ok" and "백업" not in out.summary


def test_last_nights_failed_backup_is_noticed_the_same_night(tmp_path):
    """02:30 백업이 실패하면 03:00 점검 때 마지막 백업은 24시간 30분 전이다."""
    f = _old_backup(tmp_path, 0)
    t = (NOW - timedelta(hours=24, minutes=30)).timestamp()
    os.utime(f, (t, t))
    assert backup_problem(str(tmp_path), NOW)


def test_leftover_from_killed_run_does_not_break_next_backup(tmp_path):
    """컨테이너에서는 PID가 늘 1이라, 강제 종료된 실행이 남긴 압축 파일과 이름이 겹친다."""
    out = tmp_path / "out"
    out.mkdir()
    env = {"PATH": f"{_fake_dump(tmp_path, OK_DUMP)}{os.pathsep}{os.environ['PATH']}",
           "TMPDIR": tmp_path.as_posix(), "BACKUP_DIR": out.as_posix(),
           "MEETING_DB_HOST": "h", "MEETING_DB_USER": "u", "MEETING_DB_PASSWORD": "p", "MEETING_DB_NAME": "x"}
    # exec는 PID를 바꾸지 않으므로 스크립트가 쓸 이름을 미리 만들어 둘 수 있다
    r = subprocess.run(["bash", "-c", f'touch "{out}/.partial-$$.sql.gz"; exec bash "{SCRIPT}"'], env=env,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert r.returncode == 0, r.stderr
    [f] = out.iterdir()
    assert b"Dump completed" in gzip.decompress(f.read_bytes())
