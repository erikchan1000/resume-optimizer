"""Unit tests for the empirical reCAPTCHA gate classifier (jobswarm/captcha.py)."""

from __future__ import annotations

from typing import Any

from jobswarm.captcha import acquire_hcaptcha_token, acquire_token, describe_blocker, probe_gate

class _FakePage:
    """Minimal page double; responses keyed by JS snippet marker."""

    def __init__(
        self,
        classify: dict[str, Any],
        token: dict[str, Any] | None = None,
        hcaptcha_token: dict[str, Any] | None = None,
    ) -> None:
        self._classify = classify
        self._token = token or {"ok": False, "error": "not-attempted"}
        self._hcaptcha_token = hcaptcha_token or {"ok": False, "error": "not-attempted"}
        self.token_calls = 0
        self.hcaptcha_token_calls = 0

    def evaluate(self, expression: str, arg: Any = None, **kwargs: Any) -> Any:
        if "async (hcaptchaSitekey)" in expression:
            self.hcaptcha_token_calls += 1
            return self._hcaptcha_token
        if "async (sitekey)" in expression:
            self.token_calls += 1
            return self._token
        return self._classify

def _classify(
    *,
    frames: list[dict[str, Any]] | None = None,
    body: str = "",
    grecaptcha: bool = True,
    hcaptcha: bool = False,
    hcaptcha_sitekey: str = "",
) -> dict[str, Any]:
    return {
        "frames": frames or [],
        "hasGrecaptcha": grecaptcha,
        "hasEnterprise": grecaptcha,
        "hasHcaptcha": hcaptcha,
        "hcaptchaSitekey": hcaptcha_sitekey,
        "bodySample": body,
    }


_ANCHOR = {
    "kind": "recaptcha_anchor",
    "src": "https://www.recaptcha.net/recaptcha/enterprise/anchor?k=6LezdY0tAAAAAEnollNLCAI0z1VDGwM7A",
    "width": 256,
    "height": 60,
    "visible": False,
}
_BFRAME_HIDDEN = {
    "kind": "recaptcha_bframe",
    "src": "https://www.recaptcha.net/recaptcha/enterprise/bframe?k=6LezdY0tAAAAAEnollNLCAI0z1VDGwM7A",
    "width": 1263,
    "height": 150,
    "visible": False,
}
_BFRAME_VISIBLE = {**_BFRAME_HIDDEN, "visible": True}


def test_probe_gate_extracts_sitekey_and_classifies_invisible() -> None:
    page = _FakePage(_classify(frames=[_ANCHOR, _BFRAME_HIDDEN]))
    gate = probe_gate(page)
    assert gate["has_recaptcha"] is True
    assert gate["sitekey"] == "6LezdY0tAAAAAEnollNLCAI0z1VDGwM7A"
    assert gate["visible_bframe"] is False
    assert gate["wall_text"] is None


def test_invisible_recaptcha_with_issued_token_is_not_a_blocker() -> None:
    page = _FakePage(
        _classify(frames=[_ANCHOR, _BFRAME_HIDDEN]),
        token={"ok": True, "length": 2404},
    )
    assert describe_blocker(page) is None
    assert page.token_calls == 1


def test_invisible_recaptcha_that_refuses_token_is_a_blocker() -> None:
    page = _FakePage(
        _classify(frames=[_ANCHOR, _BFRAME_HIDDEN]),
        token={"ok": False, "error": "execute-timeout-challenge-likely"},
    )
    reason = describe_blocker(page, token_timeout_ms=1000)
    assert reason is not None
    assert "refused to issue a token" in reason


def test_displayed_image_challenge_fails_closed_without_calling_execute() -> None:
    page = _FakePage(_classify(frames=[_ANCHOR, _BFRAME_VISIBLE]))
    reason = describe_blocker(page)
    assert reason == "reCAPTCHA challenge is actively displayed (image challenge required)"
    assert page.token_calls == 0


def test_visible_turnstile_widget_requires_solving() -> None:
    page = _FakePage(
        _classify(
            frames=[
                {
                    "kind": "turnstile",
                    "src": "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/x",
                    "width": 300,
                    "height": 65,
                    "visible": True,
                }
            ]
        )
    )
    reason = describe_blocker(page)
    assert reason is not None
    assert "turnstile" in reason


def test_cloudflare_wall_text_fails_closed() -> None:
    page = _FakePage(_classify(body="Just a moment... checking your browser"))
    reason = describe_blocker(page)
    assert reason is not None
    assert "Anti-bot verification wall" in reason


def test_page_without_recaptcha_is_not_a_blocker() -> None:
    page = _FakePage(_classify(body="Application form"))
    assert describe_blocker(page) is None
    assert page.token_calls == 0

_HCAPTCHA_SITEKEY = "e33f87f8-88ec-4e1a-9a13-df9bbb1d8120"

def test_probe_gate_extracts_hcaptcha_sitekey_and_ignores_hidden_frames() -> None:
    page = _FakePage(
        _classify(
            frames=[{"kind": "hcaptcha", "src": "https://newassets.hcaptcha.com/x", "width": 1265, "height": 813, "visible": False}],
            hcaptcha=True,
            hcaptcha_sitekey=_HCAPTCHA_SITEKEY,
        )
    )
    gate = probe_gate(page)
    assert gate["visible_other_captcha"] == []
    assert gate["has_hcaptcha"] is True
    assert gate["hcaptcha_sitekey"] == _HCAPTCHA_SITEKEY


def test_passive_hcaptcha_with_issued_token_is_not_a_blocker() -> None:
    page = _FakePage(
        _classify(hcaptcha=True, hcaptcha_sitekey=_HCAPTCHA_SITEKEY),
        hcaptcha_token={"ok": True, "length": 2042},
    )
    assert describe_blocker(page) is None
    assert page.hcaptcha_token_calls == 1
    assert page.token_calls == 0

def test_hcaptcha_that_refuses_token_is_a_blocker() -> None:
    page = _FakePage(
        _classify(hcaptcha=True, hcaptcha_sitekey=_HCAPTCHA_SITEKEY),
        hcaptcha_token={"ok": False, "error": "execute-timeout-challenge-likely"},
    )
    reason = describe_blocker(page, token_timeout_ms=1000)
    assert reason is not None
    assert "hCaptcha gate refused to issue a token" in reason

def test_visible_hcaptcha_widget_requires_solving() -> None:
    page = _FakePage(
        _classify(
            frames=[{"kind": "hcaptcha", "src": "https://newassets.hcaptcha.com/x", "width": 300, "height": 80, "visible": True}],
            hcaptcha=True,
            hcaptcha_sitekey=_HCAPTCHA_SITEKEY,
        )
    )
    reason = describe_blocker(page)
    assert reason is not None
    assert "hcaptcha" in reason
    assert page.hcaptcha_token_calls == 0

def test_acquire_hcaptcha_token_requires_sitekey() -> None:
    page = _FakePage(_classify(hcaptcha=True, hcaptcha_sitekey=""))
    assert acquire_hcaptcha_token(page, timeout_ms=1000) == {"ok": False, "error": "no-sitekey"}


def test_acquire_token_requires_sitekey() -> None:
    page = _FakePage(_classify(frames=[{**_ANCHOR, "src": "https://www.recaptcha.net/recaptcha/enterprise/anchor?ar=1"}]))
    assert acquire_token(page, timeout_ms=1000) == {"ok": False, "error": "no-sitekey"}
