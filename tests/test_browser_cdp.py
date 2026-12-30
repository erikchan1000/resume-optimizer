"""Unit tests for Docker Xvfb CDP browser session routing and remote file upload."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jobswarm.browser import (
    open_browser_session,
    resolve_cdp_url,
    set_file_chooser_for_session,
    set_input_file_for_session,
)


def test_resolve_cdp_url_precedence_and_local_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("JOBSWARM_CDP_URL=http://127.0.0.1:9222\n", encoding="utf-8")
    monkeypatch.delenv("JOBSWARM_CDP_URL", raising=False)

    assert resolve_cdp_url(tmp_path) == "http://127.0.0.1:9222"
    assert resolve_cdp_url(tmp_path, cdp_url="http://127.0.0.1:9333") == "http://127.0.0.1:9333"
    assert resolve_cdp_url(tmp_path, cdp_url="local") is None

    monkeypatch.setenv("JOBSWARM_CDP_URL", "http://127.0.0.1:9444")
    assert resolve_cdp_url(tmp_path) == "http://127.0.0.1:9444"

    monkeypatch.setenv("JOBSWARM_CDP_URL", "off")
    assert resolve_cdp_url(tmp_path) is None


class _FakePage:
    def __init__(self) -> None:
        self.closed = False
        self.viewport: dict[str, int] | None = None

    def set_viewport_size(self, vp: dict[str, int]) -> None:
        self.viewport = vp

    def close(self) -> None:
        self.closed = True

class _FakeCDPSession:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any] | None]] = []

    def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.sent.append((method, params))
        return {}

class _FakeContext:
    def __init__(self) -> None:
        self.pages: list[_FakePage] = []
        self.closed = False
        self.cdp_sessions: list[_FakeCDPSession] = []

    def new_page(self) -> _FakePage:
        page = _FakePage()
        self.pages.append(page)
        return page

    def new_cdp_session(self, page: _FakePage) -> _FakeCDPSession:
        session = _FakeCDPSession()
        self.cdp_sessions.append(session)
        return session

    def close(self) -> None:
        self.closed = True

class _FakeBrowser:
    def __init__(self, ctx: _FakeContext) -> None:
        self.contexts = [ctx]
        self.closed = False
        self.new_context_calls = 0
        self.new_context_kwargs: list[dict[str, Any]] = []

    def new_context(self, **kwargs: Any) -> _FakeContext:
        self.new_context_calls += 1
        self.new_context_kwargs.append(kwargs)
        return self.contexts[0]

    def close(self) -> None:
        self.closed = True


class _FakeChromium:
    def __init__(self, *, fail_cdp: bool = False) -> None:
        self.fail_cdp = fail_cdp
        self.cdp_calls: list[str] = []
        self.local_calls: int = 0
        self.ctx = _FakeContext()
        self.browser = _FakeBrowser(self.ctx)

    def connect_over_cdp(self, url: str, timeout: int = 15000) -> _FakeBrowser:
        self.cdp_calls.append(url)
        if self.fail_cdp:
            raise ConnectionError("connection refused")
        return self.browser

    def launch_persistent_context(self, *args: Any, **kwargs: Any) -> _FakeContext:
        self.local_calls += 1
        return self.ctx


class _FakePlaywright:
    def __init__(self, *, fail_cdp: bool = False) -> None:
        self.chromium = _FakeChromium(fail_cdp=fail_cdp)


def test_open_browser_session_uses_cdp_and_cleans_up_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBSWARM_CDP_URL", "http://127.0.0.1:9222")
    fake_p = _FakePlaywright()

    with open_browser_session(fake_p, tmp_path / "prof", repo_root=tmp_path) as session:
        assert session.is_cdp is True
        assert session.cdp_url == "http://127.0.0.1:9222"
        # CDP mode MUST NOT call set_viewport_size: it emits Emulation.setDeviceMetricsOverride,
        # a sensitive CDP method that makes reCAPTCHA Enterprise issue a challenge instead of a token.
        assert session.page.viewport is None

    assert fake_p.chromium.cdp_calls == ["http://127.0.0.1:9222"]
    assert fake_p.chromium.local_calls == 0
    assert fake_p.chromium.ctx.pages[0].closed is True
    # Each CDP job runs in a fresh browser context (no accumulated cookies/storage),
    # and that context is closed afterwards.
    assert fake_p.chromium.browser.new_context_calls == 1
    assert fake_p.chromium.ctx.closed is True
    assert fake_p.chromium.browser.closed is True

def test_open_browser_session_cdp_pins_macos_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBSWARM_CDP_URL", "http://127.0.0.1:9222")
    fake_p = _FakePlaywright()

    with open_browser_session(fake_p, tmp_path / "prof", repo_root=tmp_path):
        pass

    kwargs = fake_p.chromium.browser.new_context_kwargs[0]
    # macOS UA + UA-CH must be set at the context level so they propagate into
    # cross-origin CAPTCHA iframes (hCaptcha on Lever runs in an OOPIF).
    assert kwargs["user_agent"].startswith("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)")
    assert "Chrome/159.0.0.0" in kwargs["user_agent"]
    # no_viewport avoids Emulation.setDeviceMetricsOverride (flagged as automation).
    assert kwargs["no_viewport"] is True

    session = fake_p.chromium.ctx.cdp_sessions[0]
    methods = [m for m, _ in session.sent]
    assert "Page.addScriptToEvaluateOnNewDocument" in methods
    script = next(p for m, p in session.sent if m == "Page.addScriptToEvaluateOnNewDocument")
    assert "MacIntel" in script["source"]
    assert "ANGLE (Apple, ANGLE Metal Renderer" in script["source"]
    assert "colorDepth" not in script["source"]


def test_open_browser_session_cdp_fails_loudly_without_local_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBSWARM_CDP_URL", "http://127.0.0.1:9222")
    fake_p = _FakePlaywright(fail_cdp=True)

    with pytest.raises(RuntimeError, match="docker compose up -d browser"):
        with open_browser_session(fake_p, tmp_path / "prof", repo_root=tmp_path):
            pass

    assert fake_p.chromium.local_calls == 0


def test_set_input_file_sends_buffer_over_cdp_and_path_locally(tmp_path: Path) -> None:
    pdf = tmp_path / "Erik_Chan_Resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")

    calls: list[Any] = []

    class _Loc:
        def set_input_files(self, files: Any, timeout: int = 8000) -> None:
            calls.append((files, timeout))

    class _Chooser:
        def set_files(self, files: Any) -> None:
            calls.append(files)

    set_input_file_for_session(_Loc(), pdf, is_cdp=True, timeout=5000)
    assert isinstance(calls[-1][0], dict)
    assert calls[-1][0]["name"] == "Erik_Chan_Resume.pdf"
    assert calls[-1][0]["mimeType"] == "application/pdf"
    assert calls[-1][0]["buffer"] == b"%PDF-1.4 fake"
    assert calls[-1][1] == 5000

    set_input_file_for_session(_Loc(), pdf, is_cdp=False, timeout=5000)
    assert calls[-1][0] == str(pdf.resolve())

    set_file_chooser_for_session(_Chooser(), pdf, is_cdp=True)
    assert isinstance(calls[-1], dict) and calls[-1]["buffer"] == b"%PDF-1.4 fake"
