"""compose.oracle.yml 설정 검사 (컨테이너는 띄우지 않는다)."""
import json
import shutil
import subprocess

import pytest

from tests.conftest import ROOT

pytestmark = pytest.mark.skipif(not shutil.which("docker"), reason="Docker CLI 없음")
ENV = {"MEETING_DB_HOST": "10.0.1.5", "MEETING_DB_USER": "meeting", "MEETING_DB_PASSWORD": "'p@ss$x#1'",
       "MEETING_PUBLIC_HOST": "meeting.example.com"}


def _config(tmp_path, env):
    """저장소의 .env를 건드리지 않도록 필요한 파일만 임시 폴더에 복사해 검사한다."""
    shutil.copy(ROOT / "compose.oracle.yml", tmp_path)
    (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    return subprocess.run(["docker", "compose", "-f", "compose.oracle.yml", "--profile", "tools",
                           "config", "--format", "json"], cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path)})


@pytest.fixture
def services(tmp_path):
    r = _config(tmp_path, ENV)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["services"]


def test_no_mysql_service_and_tls_required(services):
    assert set(services) == {"caddy", "webapp", "scheduler", "migrate", "backup"}
    for name in ("webapp", "scheduler", "migrate"):
        env = services[name]["environment"]
        assert env["MEETING_DB_REQUIRE_TLS"] == "true" and env["MEETING_DATABASE_URL"] == ""
        assert env["MEETING_DB_PASSWORD"].replace("$$", "$") == "p@ss$x#1"


def test_only_caddy_publishes_ports(services):
    assert {n for n, s in services.items() if s.get("ports")} == {"caddy"}
    assert {p["published"] for p in services["caddy"]["ports"]} == {"80", "443"}


def test_backup_folder_is_read_only_for_scheduler(services):
    def mount(name):
        return next(v for v in services[name]["volumes"] if v["target"] == "/backups")
    assert mount("scheduler")["read_only"] is True and not mount("backup").get("read_only")
    assert services["scheduler"]["environment"]["MEETING_BACKUP_DIR"] == "/backups"


def test_backup_gets_only_database_settings(services):
    assert not [k for k in services["backup"]["environment"] if "TOKEN" in k or "SLACK" in k]


@pytest.mark.parametrize("missing", ["MEETING_DB_HOST", "MEETING_DB_PASSWORD", "MEETING_PUBLIC_HOST"])
def test_missing_setting_stops_with_message(tmp_path, missing):
    r = _config(tmp_path, {k: v for k, v in ENV.items() if k != missing})
    assert r.returncode != 0 and missing in r.stderr


def test_no_platform_pinned(services):
    assert not [n for n, s in services.items() if s.get("platform")]
