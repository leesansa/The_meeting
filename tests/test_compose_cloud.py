"""compose.prod.yml에 compose.cloud.yml을 겹친 설정 검사 (컨테이너는 띄우지 않는다)."""
import json
import shutil
import subprocess

import pytest

from tests.conftest import ROOT

pytestmark = pytest.mark.skipif(not shutil.which("docker"), reason="Docker CLI 없음")
PASSWORD = 'p@ss$x#1"q'
ENV = {"MEETING_ENV": "dev", "MEETING_DEV_LOGIN_EMAIL": "dev@example.com",
       "MYSQL_ROOT_PASSWORD": "root-pw", "MYSQL_APP_PASSWORD": f"'{PASSWORD}'",
       "MEETING_PUBLIC_HOST": "meeting.example.com", "MEETING_SLACK_BOT_TOKEN": "xoxb-test",
       "MEETING_SLACK_CLIENT_SECRET": "client-secret", "MEETING_SESSION_SECRET": "session-secret",
       "COMPOSE_FILE": "compose.prod.yml:compose.cloud.yml"}


def _config(tmp_path, env):
    """저장소의 .env를 건드리지 않도록 필요한 파일만 임시 폴더에 복사해 검사한다."""
    for name in ("compose.prod.yml", "compose.cloud.yml"):
        shutil.copy(ROOT / name, tmp_path)
    (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    return subprocess.run(["docker", "compose", "--profile", "tools", "config", "--format", "json"],
                          cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path)})


def _services(tmp_path, env):
    r = _config(tmp_path, env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["services"]


@pytest.fixture(scope="module")
def services(tmp_path_factory):
    return _services(tmp_path_factory.mktemp("compose"), ENV)


def _plain(value):
    return value.replace("$$", "$")  # config 출력은 $를 $$로 적는다


def test_base_config_is_unchanged_without_cloud_file(tmp_path):
    base = _services(tmp_path, ENV | {"COMPOSE_FILE": "compose.prod.yml"})
    assert set(base) == {"mysql", "webapp", "scheduler", "migrate"}
    assert "MEETING_BACKUP_DIR" not in base["scheduler"]["environment"] and not base["scheduler"].get("volumes")


@pytest.mark.parametrize("files", ["compose.prod.yml", ENV["COMPOSE_FILE"]])
def test_only_webapp_receives_login_secrets(tmp_path, files):
    services = _services(tmp_path, ENV | {"COMPOSE_FILE": files})
    for name in ("webapp", "scheduler", "migrate"):
        env = services[name]["environment"]
        assert env["MEETING_ENV"] == "prod" and env["MEETING_DEV_LOGIN_EMAIL"] == ""
        assert env["MYSQL_ROOT_PASSWORD"] == env["MYSQL_APP_PASSWORD"] == ""
    web = services["webapp"]["environment"]
    for key in ("MEETING_SLACK_CLIENT_SECRET", "MEETING_SESSION_SECRET"):
        assert web[key] == ENV[key]
        for name in ("scheduler", "migrate"):
            assert services[name]["environment"][key] == ""
    for name in ("scheduler", "migrate"):
        for key in ("MEETING_DATABASE_URL", "MEETING_DB_HOST", "MEETING_DB_PORT",
                    "MEETING_DB_USER", "MEETING_DB_PASSWORD", "MEETING_DB_NAME"):
            assert services[name]["environment"][key] == web[key]


def test_only_caddy_is_reachable_from_outside(services):
    outside = {(n, p["published"]) for n, s in services.items() for p in s.get("ports", [])
               if p.get("host_ip") != "127.0.0.1"}
    assert outside == {("caddy", "80"), ("caddy", "443")}


def test_backup_uses_same_account_as_app(services):
    app, backup = services["scheduler"]["environment"], services["backup"]["environment"]
    for key in ("MEETING_DB_HOST", "MEETING_DB_USER", "MEETING_DB_PASSWORD", "MEETING_DB_NAME"):
        assert app[key] == backup[key]
    assert _plain(backup["MEETING_DB_PASSWORD"]) == PASSWORD == _plain(services["mysql"]["environment"]["MYSQL_PASSWORD"])


def test_backup_gets_only_database_settings(services):
    assert all(k.startswith(("MEETING_DB_", "BACKUP_")) for k in services["backup"]["environment"])


def test_backup_waits_for_healthy_mysql(services):
    assert services["backup"]["depends_on"]["mysql"]["condition"] == "service_healthy"


def test_backup_folder_is_read_only_for_scheduler(services):
    def mount(name):
        return next(v for v in services[name]["volumes"] if v["target"] == "/backups")
    assert mount("scheduler")["read_only"] is True and not mount("backup").get("read_only")
    assert services["scheduler"]["environment"]["MEETING_BACKUP_DIR"] == "/backups"


def test_missing_public_host_stops_with_message(tmp_path):
    r = _config(tmp_path, {k: v for k, v in ENV.items() if k != "MEETING_PUBLIC_HOST"})
    assert r.returncode != 0 and "MEETING_PUBLIC_HOST" in r.stderr


def test_webapp_serves_frontend(services):
    web = services["webapp"]
    assert web["command"] == ["uvicorn", "meeting.webapp.server:create_app", "--factory",
                              "--host", "0.0.0.0", "--port", "8501"]
    assert web["healthcheck"]["test"] == [
        "CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/api/health')"
    ]
    assert all("secrets.toml" not in str(volume) for volume in web.get("volumes", []))
