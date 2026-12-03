import importlib

from fastapi.testclient import TestClient


def preflight(monkeypatch, origins, origin):
    monkeypatch.setenv("CORS_ORIGINS", origins)
    from app import main
    main = importlib.reload(main)
    r = TestClient(main.app).options("/solve", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type"})
    return r.headers.get("access-control-allow-origin")


def test_configured_origin_allowed_with_trailing_slash(monkeypatch):
    assert preflight(monkeypatch, "https://app.vercel.app/", "https://app.vercel.app") \
        == "https://app.vercel.app"


def test_other_origin_refused(monkeypatch):
    assert preflight(monkeypatch, "https://app.vercel.app", "https://evil.example") is None
