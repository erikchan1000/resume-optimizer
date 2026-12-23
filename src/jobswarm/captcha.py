"""Empirical reCAPTCHA / anti-bot gate handling.

The gate is NOT "a reCAPTCHA iframe exists" — ATS pages like Ashby embed invisible
reCAPTCHA Enterprise on every application page. The real question is whether the
page challenges us (a visible challenge widget/wall) or silently issues a token
to a real-looking browser. This module:

  - classifies reCAPTCHA iframes as passive (invisible / v3) vs active challenge,
  - actively asks ``grecaptcha[.enterprise].execute`` for a token in the page's
    main world to prove the gate is passable,
  - fails closed with a precise description if a challenge or wall is actually shown.
"""

from __future__ import annotations

import time
import weakref
from typing import Any

_GATE_PASSED: "weakref.WeakKeyDictionary[Any, str]" = weakref.WeakKeyDictionary()

_WALL_TEXT_PATTERNS = (
    "just a moment...",
    "checking your browser",
    "attention required! | cloudflare",
    "verify you are human",
    "i'm not a robot",
)

_CLASSIFY_JS = """
() => {
  const frames = [];
  for (const f of document.querySelectorAll('iframe')) {
    const src = f.src || '';
    const low = src.toLowerCase();
    let kind = null;
    if (low.includes('recaptcha') && low.includes('/anchor')) kind = 'recaptcha_anchor';
    else if (low.includes('recaptcha') && low.includes('/bframe')) kind = 'recaptcha_bframe';
    else if (low.includes('hcaptcha')) kind = 'hcaptcha';
    else if (low.includes('turnstile') || low.includes('challenges.cloudflare.com')) kind = 'turnstile';
    if (!kind) continue;
    const r = f.getBoundingClientRect();
    const parent = f.parentElement;
    const cs = parent ? getComputedStyle(parent) : null;
    const visible = r.width > 0 && r.height > 0 &&
      (!cs || (cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0'));
    frames.push({
      kind,
      src: src.slice(0, 300),
      width: Math.round(r.width),
      height: Math.round(r.height),
      visible,
    });
  }
  const body = document.body ? (document.body.innerText || '') : '';
  return {
    frames,
    hasGrecaptcha: typeof window.grecaptcha !== 'undefined',
    hasEnterprise: !!(window.grecaptcha && window.grecaptcha.enterprise),
    bodySample: body.slice(0, 4000),
  };
}
"""

_TOKEN_JS = """
async (sitekey) => {
  if (!sitekey) return { ok: false, error: 'no-sitekey' };
  const g = window.grecaptcha;
  if (!g) return { ok: false, error: 'grecaptcha-not-loaded' };
  const api = (g.enterprise && typeof g.enterprise.execute === 'function') ? g.enterprise
            : (typeof g.execute === 'function' ? g : null);
  if (!api) return { ok: false, error: 'no-execute-api' };
  return await new Promise((resolve) => {
    let settled = false;
    const finish = (payload) => { if (!settled) { settled = true; clearTimeout(timer); resolve(payload); } };
    const timer = setTimeout(
      () => finish({ ok: false, error: 'execute-timeout-challenge-likely' }),
      20000,
    );
    try {
      const run = () => {
        let p;
        try { p = api.execute(sitekey, { action: 'job_apply' }); }
        catch (e) { return finish({ ok: false, error: String(e) }); }
        Promise.resolve(p).then((tok) => {
          if (tok && String(tok).length > 20) finish({ ok: true, length: String(tok).length });
          else finish({ ok: false, error: 'empty-token' });
        }).catch((e) => finish({ ok: false, error: String(e) }));
      };
      if (typeof api.ready === 'function') api.ready(run);
      else run();
    } catch (e) {
      finish({ ok: false, error: String(e) });
    }
  });
}
"""


def _eval(page: Any, expression: str, arg: Any = None) -> Any:
    """Evaluate in the page's MAIN world (Patchright defaults to an isolated world)."""
    try:
        return page.evaluate(expression, arg, isolated_context=False)
    except TypeError:
        # Plain Playwright has no isolated_context keyword; its evaluate is main-world.
        return page.evaluate(expression, arg)


def _sitekey_from(frames: list[dict[str, Any]]) -> tuple[str, bool]:
    for f in frames:
        src = f.get("src", "")
        if "k=" in src:
            key = src.split("k=", 1)[1].split("&", 1)[0]
            if key and len(key) > 10:
                enterprise = "/enterprise/" in src
                return key, enterprise
    return "", False


def probe_gate(page: Any) -> dict[str, Any]:
    """Classify the page's anti-bot surface without guessing."""
    info = _eval(page, _CLASSIFY_JS)
    frames = info.get("frames", [])
    recaptcha_frames = [f for f in frames if f["kind"].startswith("recaptcha")]
    visible_captcha = [f for f in frames if f["visible"] and f["kind"] in ("hcaptcha", "turnstile")]
    visible_bframe = [f for f in recaptcha_frames if f["kind"] == "recaptcha_bframe" and f["visible"] and f["width"] > 200]
    visible_anchor = [f for f in recaptcha_frames if f["kind"] == "recaptcha_anchor" and f["visible"] and f["width"] > 0]

    body_lower = (info.get("bodySample") or "").lower()
    wall = next((p for p in _WALL_TEXT_PATTERNS if p in body_lower), None)

    return {
        "has_recaptcha": bool(recaptcha_frames),
        "recaptcha_frames": recaptcha_frames,
        "visible_bframe": bool(visible_bframe),
        "visible_anchor": bool(visible_anchor),
        "visible_other_captcha": [f["kind"] for f in visible_captcha],
        "wall_text": wall,
        "has_grecaptcha": bool(info.get("hasGrecaptcha")),
        "has_enterprise": bool(info.get("hasEnterprise")),
        "sitekey": _sitekey_from(recaptcha_frames)[0],
    }


def acquire_token(page: Any, *, timeout_ms: int = 25000) -> dict[str, Any]:
    """Ask the page's own reCAPTCHA API for a token in the main world."""
    gate = probe_gate(page)
    sitekey = gate.get("sitekey") or ""
    if not sitekey:
        return {"ok": False, "error": "no-sitekey"}
    if not gate.get("has_recaptcha"):
        return {"ok": False, "error": "no-recaptcha"}

    deadline = time.time() + timeout_ms / 1000.0
    last: dict[str, Any] = {"ok": False, "error": "not-attempted"}
    while time.time() < deadline:
        last = _eval(page, _TOKEN_JS, sitekey)
        if last.get("ok"):
            return last
        # An empty token means the script is still initializing; retry until the deadline.
        # Only an execute timeout is treated as a real challenge.
        if last.get("error") != "empty-token":
            return last
        time.sleep(1.0)
    return last


def _classify_once(page: Any, *, token_timeout_ms: int) -> str | None:
    # A token already issued for this exact page URL means the page is passable;
    # re-executing grecaptcha would re-roll the risk score and can flip to a challenge.
    try:
        if _GATE_PASSED.get(page) == page.url:
            return None
    except Exception:
        pass

    gate = probe_gate(page)

    if gate.get("wall_text"):
        return f"Anti-bot verification wall detected ({gate['wall_text']!r})"

    if gate.get("visible_other_captcha"):
        kinds = ", ".join(gate["visible_other_captcha"])
        return f"Visible interactive CAPTCHA widget requires solving ({kinds})"

    if gate.get("visible_bframe"):
        return "reCAPTCHA challenge is actively displayed (image challenge required)"

    if not gate.get("has_recaptcha"):
        return None

    # reCAPTCHA exists (invisible/v3 or an anchor-only widget). It is a blocker only
    # if the page's own API refuses to issue a token.
    token = acquire_token(page, timeout_ms=token_timeout_ms)
    if token.get("ok"):
        try:
            _GATE_PASSED[page] = page.url
        except Exception:
            pass
        return None
    return (
        "reCAPTCHA gate refused to issue a token without challenge "
        f"({token.get('error', 'unknown')})"
    )


def describe_blocker(
    page: Any,
    *,
    token_timeout_ms: int = 25000,
    reload_attempts: int = 0,
) -> str | None:
    """Return None when the page is usable (no gate or token issued), else a reason.

    reCAPTCHA Enterprise escalates probabilistically: the same URL can refuse a token
    on one load and issue one on the next. Verified empirically that only a fresh
    browser context re-rolls the score (`replay_flow` retries with a new context);
    a same-context reload does not change the outcome, so `reload_attempts` defaults 0.
    """
    reason = _classify_once(page, token_timeout_ms=token_timeout_ms)
    attempts = 0
    while reason is not None and attempts < reload_attempts:
        attempts += 1
        try:
            # Full reload of the same tab = fresh reCAPTCHA state (re-rolls the score)
            # without invalidating the caller's `page` handle.
            page.goto(page.url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)
        except Exception:
            break
        reason = _classify_once(page, token_timeout_ms=token_timeout_ms)
    return reason
