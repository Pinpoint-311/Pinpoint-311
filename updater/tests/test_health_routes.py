"""API probes go to the backend's own address when the instance names one.

Where the front proxy routes /api (not the frontend container), the frontend's
port answers /api/health/quick with the page; probing it there made a healthy
instance look broken after every upgrade, rollback or restart.
"""
import httpx

from pinpoint_updater.health import AppProbe


def _transport(seen):
    def handler(request):
        seen.append(str(request.url))
        if request.url.port == 58000 and request.url.path.startswith("/api/"):
            return httpx.Response(200, json={"status": "ok", "version": "1.0.0"})
        return httpx.Response(200, text="<!doctype html>")
    return httpx.MockTransport(handler)


def test_api_paths_use_api_url_and_pages_use_app_url():
    seen = []
    probe = AppProbe("http://127.0.0.1:53000", api_url="http://127.0.0.1:58000", transport=_transport(seen))
    assert probe.quick()["version"] == "1.0.0"
    assert probe.status("/") == 200 and probe.status("/api/services/") == 200
    assert seen == ["http://127.0.0.1:58000/api/health/quick", "http://127.0.0.1:53000/",
                    "http://127.0.0.1:58000/api/services/"]


def test_without_api_url_everything_goes_to_app_url():
    seen = []
    probe = AppProbe("http://127.0.0.1:58000", transport=_transport(seen))
    probe.quick()
    assert seen == ["http://127.0.0.1:58000/api/health/quick"]
