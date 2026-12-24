import pytest
from fastapi.testclient import TestClient

from meeting.config import Settings
from meeting.webapp.server import create_app
from tests.webapp_client import prod_settings


@pytest.fixture
def static_client(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<div id="root"></div>')
    (dist / "assets/a.js").write_text("hello")
    (tmp_path / "secret.txt").write_text("SECRET")
    return TestClient(create_app(prod_settings(), frontend_dir=dist))


@pytest.mark.parametrize("path", ["/", "/admin/roles", "/other.txt"])
def test_client_routes_return_index(static_client, path):
    r = static_client.get(path)
    assert '<div id="root">' in r.text
    assert r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/api", "/api/nope"])
@pytest.mark.parametrize("method", ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
def test_unknown_api_is_json_404(static_client, path, method):
    r = static_client.request(method, path)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/admin/roles", "/assets/a.js", "/api/health"])
def test_head_matches_get(static_client, path):
    r = static_client.get(path)
    head = static_client.head(path)
    assert r.status_code == head.status_code == 200
    assert not head.content
    for key in ("content-type", "content-length", "content-security-policy", "x-content-type-options",
                "referrer-policy"):
        assert head.headers[key] == r.headers[key]


def test_assets(static_client):
    assert static_client.get("/assets/a.js").text == "hello"
    assert static_client.get("/assets/none.js").status_code == 404


@pytest.mark.parametrize("path", ["/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"])
def test_files_outside_dist_are_not_served(static_client, path):
    assert "SECRET" not in static_client.get(path).text


def test_missing_dist(tmp_path):
    with pytest.raises(ValueError, match="index.html"):
        create_app(prod_settings(), frontend_dir=tmp_path)
    dev = Settings(_env_file=None, env="dev", db_host="mysql")
    client = TestClient(create_app(dev, frontend_dir=tmp_path))
    assert client.get("/").status_code == 404
    assert client.get("/api/health").json() == {"ok": True}
