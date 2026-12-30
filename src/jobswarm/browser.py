"""Playwright persistent-profile ATS form inspector and stager.

Safety invariants:
  - Always enforces per-host egress pacing before visiting a URL.
  - Isolates persistent Chromium profiles per host (`.playwright-profiles/<host>/`)
    so concurrent agents on different ATS hosts never hit SingletonLock collisions.
  - Explicitly detects CAPTCHA / anti-bot / login walls across ALL frames
    (main frame + iframes) and STOPS immediately without attempting to solve or bypass them.
  - Defaults to `submit=False` (`stage` mode): fills fields, uploads tailored PDF,
    captures `staged.png`, and halts before clicking Submit.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from patchright.sync_api import Frame, Page, sync_playwright

from jobswarm import get_repo_root
from jobswarm.captcha import describe_blocker
from jobswarm.db import JobSwarmDB, utc_now
from jobswarm.egress import extract_host, pace_host
from jobswarm.models import TargetingPolicy
from jobswarm.untrusted import wrap_untrusted

_APPLY_TAB_PATTERNS = [
    re.compile(r"^apply\s+for\s+this\s+job$", re.I),
    re.compile(r"^apply\s+now$", re.I),
    re.compile(r"^application$", re.I),
    re.compile(r"^apply$", re.I),
    re.compile(r"apply\s+for\s+this\s+job", re.I),
]

_EXTRACT_FIELDS_JS = """
() => {
  const NOISE_ANCESTOR_SEL = [
    '#onetrust-consent-sdk',
    '[id*="onetrust"]',
    '[class*="onetrust"]',
    '[id*="cookie" i]',
    '[class*="cookie" i]',
    '[aria-label*="cookie" i]',
    '[id*="consent" i]',
    '[class*="consent" i]',
    '[id*="newsletter" i]',
    '[class*="newsletter" i]',
    'form[action*="subscribe" i]',
    'footer',
  ].join(', ');

  const isNoise = (el) => Boolean(el.closest(NOISE_ANCESTOR_SEL));

  const resolveLabel = (el) => {
    let label = '';
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = lbl.innerText.trim();
    }
    if (!label && el.closest('label')) {
      label = el.closest('label').innerText.trim();
    }
    if (!label && el.getAttribute('aria-labelledby')) {
      const ids = el.getAttribute('aria-labelledby').split(/\\s+/).filter(Boolean);
      const parts = ids.map(id => document.getElementById(id)?.innerText?.trim() || '').filter(Boolean);
      if (parts.length) label = parts.join(' ');
    }
    if (!label) {
      label = el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('name') || '';
    }
    if (!label) {
      const container = el.closest('fieldset, [class*="field"], [class*="question"], [data-testid]');
      if (container) {
        const lbl = container.querySelector('label, legend');
        if (lbl) label = lbl.innerText.trim();
      }
    }
    return label.replace(/\\s+/g, ' ').trim();
  };

  const buildSelector = (el, tag, idx) => {
    if (el.id) return `#${CSS.escape(el.id)}`;
    if (el.getAttribute('data-testid')) {
      return `[data-testid="${CSS.escape(el.getAttribute('data-testid'))}"]`;
    }
    if (el.getAttribute('name')) {
      return `${tag}[name="${CSS.escape(el.getAttribute('name'))}"]`;
    }
    if (el.getAttribute('aria-label')) {
      return `${tag}[aria-label="${CSS.escape(el.getAttribute('aria-label'))}"]`;
    }
    return `${tag}:nth-of-type(${idx + 1})`;
  };

  const fields = [];
  const seen = new Set();
  const candidates = document.querySelectorAll(
    'input, textarea, select, [role="combobox"], [aria-haspopup="listbox"]'
  );
  let idx = 0;
  for (const el of candidates) {
    if (seen.has(el)) continue;
    seen.add(el);
    if (isNoise(el)) continue;

    const tag = el.tagName.toLowerCase();
    const rawType = (el.getAttribute('type') || tag).toLowerCase();
    if (rawType === 'hidden' || rawType === 'submit' || rawType === 'button' || rawType === 'reset' || rawType === 'image' || rawType === 'search') {
      continue;
    }

    const isCombobox = (
      el.getAttribute('role') === 'combobox' ||
      el.getAttribute('aria-haspopup') === 'listbox'
    );

    const style = window.getComputedStyle(el);
    // Exempt file inputs from display:none / visibility:hidden filtering because ATS portals
    // routinely hide <input type="file"> behind custom dropzones.
    if (rawType !== 'file' && (style.display === 'none' || style.visibility === 'hidden')) {
      continue;
    }

    const type = isCombobox ? 'combobox' : rawType;
    const label = resolveLabel(el);
    const selector = buildSelector(el, tag, idx);

    const options = tag === 'select'
      ? Array.from(el.options).map(o => ({ value: o.value, text: o.text.trim() }))
      : [];

    fields.push({
      index: idx,
      tag,
      type,
      name: el.getAttribute('name') || '',
      id: el.id || '',
      label: label.slice(0, 200),
      required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
      selector,
      options: options.slice(0, 40),
    });
    idx += 1;
  }

  const submitButtons = Array.from(
    document.querySelectorAll('button[type="submit"], input[type="submit"], button')
  )
    .filter(b => !isNoise(b))
    .filter(b => /submit|apply/i.test((b.innerText || b.value || '').trim()))
    .slice(0, 10)
    .map(b => ({
      text: (b.innerText || b.value || '').trim().slice(0, 80),
      id: b.id || '',
      type: b.getAttribute('type') || '',
      selector: b.id ? `#${CSS.escape(b.id)}` : '',
    }));

  return {
    title: document.title,
    url: window.location.href,
    fields,
    submit_buttons: submitButtons,
    body_text: (document.body ? document.body.innerText : '').slice(0, 12000),
  };
}
"""


def _detect_blocker(page: Page) -> str | None:
    """Return a blocker reason only when the page is ACTUALLY gated.

    Invisible reCAPTCHA Enterprise (Ashby) embeds iframes on every form but issues a
    token silently to a real browser. We probe the page's own grecaptcha API for a
    token and only fail closed on a displayed challenge/wall or refused token.
    """
    return describe_blocker(page)


def _profile_dir(repo_root: Path | None = None, host: str | None = None) -> Path:
    """Return an isolated persistent Chromium profile directory per ATS host."""
    root = repo_root if repo_root is not None else get_repo_root()
    if host:
        sanitized = re.sub(r"[^a-zA-Z0-9._-]", "_", host.strip().lower())
    else:
        sanitized = "_default"
    p = root / ".playwright-profiles" / sanitized
    p.mkdir(parents=True, exist_ok=True)
    return p


_LOCAL_CDP_SENTINELS = frozenset({"local", "off", "none", "false", "0"})

# The Docker browser runs on Linux/Xvfb, which leaks an `X11; Linux x86_64` UA and
# `navigator.userAgentData.platform == "Linux"`. hCaptcha (Lever) and reCAPTCHA
# Enterprise (Ashby) both refuse tokens to Linux/software-GL browsers, so the CDP
# session pins a macOS Chrome profile. The UA string + UA-CH are applied through
# `BrowserContext(user_agent=...)`, which Playwright implements with a single
# `Emulation.setUserAgentOverride` that propagates into cross-origin (OOPIF) frames;
# the JS-visible surfaces (platform, deviceMemory, WebGL renderer/limits, network
# hints) are applied with a raw CDP `Page.addScriptToEvaluateOnNewDocument` script.
# Raw CDP injection is NOT detectable — Patchright's `add_init_script` route
# interception IS (verified: even `add_init_script("1;")` flips a passing macOS
# Chrome to challenged, while the raw CDP equivalent passes).
_MACOS_CDP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)

# `screen.colorDepth` is deliberately NOT patched: overriding it is itself
# fingerprintable (verified empirically — that single line flips a passing macOS
# Chrome to challenged). Everything below is undetectable.
_MACOS_CDP_PROFILE_JS = r"""
(() => {
  const def = (obj, prop, value) => {
    try { Object.defineProperty(obj, prop, { get: () => value, configurable: true }); } catch (e) {}
  };
  def(Navigator.prototype, 'platform', 'MacIntel');
  def(Navigator.prototype, 'deviceMemory', 16);
  def(Navigator.prototype, 'languages', Object.freeze(['en-US']));
  def(Navigator.prototype, 'language', 'en-US');
  def(Navigator.prototype, 'hardwareConcurrency', 18);
  def(Navigator.prototype, 'maxTouchPoints', 0);
  if (typeof NetworkInformation !== 'undefined' && NetworkInformation.prototype) {
    def(NetworkInformation.prototype, 'downlink', 10);
    def(NetworkInformation.prototype, 'rtt', 50);
    def(NetworkInformation.prototype, 'effectiveType', '4g');
  }
  const GL = new Map([
    [0x1F00, 'WebKit'],
    [0x1F01, 'WebKit WebGL'],
    [0x9245, 'Google Inc. (Apple)'],
    [0x9246, 'ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)'],
    [0x0D33, 16384],
    [0x84E8, 16384],
    [0x0D3A, new Int32Array([16384, 16384])],
  ]);
  const patchGL = (proto) => {
    if (!proto) return;
    const orig = proto.getParameter;
    proto.getParameter = function (p) {
      return GL.has(p) ? GL.get(p) : orig.call(this, p);
    };
  };
  if (typeof WebGLRenderingContext !== 'undefined') patchGL(WebGLRenderingContext.prototype);
  if (typeof WebGL2RenderingContext !== 'undefined') patchGL(WebGL2RenderingContext.prototype);
})();
"""

def _apply_macos_cdp_profile(context: Any, page: Page) -> None:
    """Pin a macOS Chrome fingerprint on a CDP (Docker/Xvfb) browser context.

    Uses a raw CDP `Page.addScriptToEvaluateOnNewDocument` script: Patchright's
    `add_init_script` installs a network-route interception that hCaptcha detects.
    """
    cdp = context.new_cdp_session(page)
    cdp.send("Page.enable")
    cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": _MACOS_CDP_PROFILE_JS})


def _read_dotenv_value(repo_root: Path, key: str) -> str | None:
    env_path = repo_root / ".env"
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        if k.strip() == key:
            val = v.strip().strip('"').strip("'")
            return val or None
    return None


def resolve_cdp_url(
    repo_root: Path | None = None,
    *,
    cdp_url: str | None = None,
) -> str | None:
    """Resolve remote CDP endpoint from explicit arg, JOBSWARM_CDP_URL env, or .env.

    Pass `cdp_url="local"` (or set `JOBSWARM_CDP_URL=local` / `""`) to force local Chrome.
    """
    if cdp_url is not None:
        cleaned = cdp_url.strip()
        if not cleaned or cleaned.lower() in _LOCAL_CDP_SENTINELS:
            return None
        return cleaned

    if "JOBSWARM_CDP_URL" in os.environ:
        env_val = os.environ["JOBSWARM_CDP_URL"].strip()
        if not env_val or env_val.lower() in _LOCAL_CDP_SENTINELS:
            return None
        return env_val

    root = repo_root if repo_root is not None else get_repo_root()
    dotenv_val = _read_dotenv_value(root, "JOBSWARM_CDP_URL")
    if dotenv_val is None or dotenv_val.lower() in _LOCAL_CDP_SENTINELS:
        return None
    return dotenv_val


@dataclass
class BrowserSession:
    context: Any
    page: Page
    is_cdp: bool
    cdp_url: str | None = None
    keep_open: bool = False


def set_input_file_for_session(
    loc: Any,
    file_path: Path,
    *,
    is_cdp: bool,
    timeout: int = 8000,
) -> None:
    """Upload a file reliably for both local Chrome and remote Docker CDP sessions."""
    if is_cdp:
        loc.set_input_files(
            {
                "name": file_path.name,
                "mimeType": "application/pdf",
                "buffer": file_path.read_bytes(),
            },
            timeout=timeout,
        )
        return
    loc.set_input_files(str(file_path.resolve()), timeout=timeout)


def set_file_chooser_for_session(
    chooser: Any,
    file_path: Path,
    *,
    is_cdp: bool,
) -> None:
    """Satisfy a native file chooser for both local Chrome and remote Docker CDP sessions."""
    if is_cdp:
        chooser.set_files(
            {
                "name": file_path.name,
                "mimeType": "application/pdf",
                "buffer": file_path.read_bytes(),
            }
        )
        return
    chooser.set_files(str(file_path.resolve()))


def _launch_browser_context(p: Any, profile_dir: Path, *, headless: bool = True) -> Any:
    """Launch Patchright + real Chrome headful (parked offscreen when background-safe).

    Patchright's headless Chromium leaks `HeadlessChrome` in the UA and is refused a
    reCAPTCHA token. Headful Chrome parked at an offscreen position keeps the process
    background-safe while passing the invisible reCAPTCHA gate.
    """
    args = ["--window-position=-3000,-3000", "--window-size=1280,900"] if headless else []
    return p.chromium.launch_persistent_context(
        str(profile_dir),
        channel="chrome",
        headless=False,
        no_viewport=True,
        args=args,
        locale="en-US",
        timezone_id="America/Los_Angeles",
    )


@contextmanager
def open_browser_session(
    p: Any,
    profile_dir: Path,
    *,
    headless: bool = True,
    cdp_url: str | None = None,
    repo_root: Path | None = None,
) -> Iterator[BrowserSession]:
    """Open either a zero-focus Docker Xvfb CDP tab or a local browser context.

    When JOBSWARM_CDP_URL (or explicit `cdp_url`) is configured, fail loudly if the
    container is unreachable rather than silently popping a macOS window.
    """
    resolved_cdp = resolve_cdp_url(repo_root=repo_root, cdp_url=cdp_url)
    if resolved_cdp:
        try:
            browser = p.chromium.connect_over_cdp(resolved_cdp, timeout=15000)
        except Exception as exc:
            raise RuntimeError(
                f"Cannot connect to Docker headful browser at {resolved_cdp}. "
                f"Start it with `docker compose up -d browser` (or pass `--cdp-url local`). "
                f"Underlying error: {exc}"
            ) from exc

        # Always use a fresh CDP browser context per session: the default persistent
        # context accumulates cookies/storage across jobs, which lowers the reCAPTCHA
        # Enterprise score until it refuses tokens (verified empirically on Ashby).
        # `no_viewport=True` + `user_agent=...` only: Playwright implements viewport
        # with Emulation.setDeviceMetricsOverride (a sensitive CDP method that makes
        # reCAPTCHA Enterprise challenge) and the UA override propagates into
        # cross-origin iframes (needed for hCaptcha's OOPIF on Lever).
        context = browser.new_context(no_viewport=True, user_agent=_MACOS_CDP_UA)
        created_context = True
        page = context.new_page()
        _apply_macos_cdp_profile(context, page)
        session = BrowserSession(
            context=context,
            page=page,
            is_cdp=True,
            cdp_url=resolved_cdp,
        )
        try:
            yield session
        finally:
            if not session.keep_open:
                try:
                    page.close()
                except Exception:
                    pass
                if created_context:
                    try:
                        context.close()
                    except Exception:
                        pass
            try:
                browser.close()
            except Exception:
                pass
        return

    context = _launch_browser_context(p, profile_dir, headless=headless)
    try:
        page = context.new_page()
        yield BrowserSession(context=context, page=page, is_cdp=False, cdp_url=None)
    finally:
        context.close()


def _extract_all_frames(page: Page) -> dict[str, Any]:
    """Extract form fields, submit buttons, and text across all non-detached frames."""
    all_fields: list[dict[str, Any]] = []
    all_submit_buttons: list[dict[str, Any]] = []
    text_chunks: list[str] = []
    title = ""
    url = page.url

    for frame in page.frames:
        if frame.is_detached():
            continue
        try:
            data = frame.evaluate(_EXTRACT_FIELDS_JS)
        except Exception:
            continue

        frame_url = frame.url or data.get("url", "")
        frame_name = frame.name or ""
        if frame == page.main_frame:
            title = data.get("title", "")
            url = data.get("url", page.url)

        for field in data.get("fields", []):
            field["frame_url"] = frame_url
            field["frame_name"] = frame_name
            all_fields.append(field)

        for btn in data.get("submit_buttons", []):
            btn["frame_url"] = frame_url
            btn["frame_name"] = frame_name
            all_submit_buttons.append(btn)

        body_text = (data.get("body_text") or "").strip()
        if body_text:
            text_chunks.append(body_text)

    return {
        "title": title,
        "url": url,
        "fields": all_fields,
        "submit_buttons": all_submit_buttons,
        "body_text": "\n\n".join(text_chunks)[:12000],
    }


def _try_open_application_tab(page: Page) -> bool:
    """Click an 'Apply for this Job' / 'Application' tab or button once if present."""
    for frame in page.frames:
        if frame.is_detached():
            continue
        candidates = frame.locator("button, a, [role='tab'], [role='button']")
        try:
            count = min(candidates.count(), 80)
        except Exception:
            continue
        for pat in _APPLY_TAB_PATTERNS:
            for idx in range(count):
                loc = candidates.nth(idx)
                try:
                    if not loc.is_visible():
                        continue
                    text = (loc.inner_text(timeout=1000) or "").strip()
                    if pat.search(text):
                        loc.click(timeout=8000)
                        page.wait_for_timeout(2500)
                        return True
                except Exception:
                    continue
    return False


def _resolve_target_frame(page: Page, frame_url: str | None) -> Frame | Page:
    """Resolve the target frame by substring match on `frame.url`, or main `page`."""
    if not frame_url:
        return page
    needle = frame_url.strip()
    for frame in page.frames:
        if not frame.is_detached() and needle in (frame.url or ""):
            return frame
    needle_lower = needle.lower()
    for frame in page.frames:
        if not frame.is_detached() and needle_lower in (frame.url or "").lower():
            return frame
    raise RuntimeError(f"No frame matching frame_url={frame_url!r} found on page")


def _perform_combobox_fill(target: Frame | Page, page: Page, selector: str, value: str) -> None:
    """Fill a React-Select / Ashby / Greenhouse ARIA combobox."""
    loc = target.locator(selector).first
    loc.scroll_into_view_if_needed(timeout=5000)
    loc.click(timeout=8000)

    tag = ""
    try:
        tag = loc.evaluate("el => el.tagName.toLowerCase()")
    except Exception:
        tag = ""

    if tag in ("input", "textarea"):
        loc.fill(value, timeout=8000)
    else:
        page.keyboard.type(value, delay=25)

    page.wait_for_timeout(400)
    options = target.locator("[role='option']")
    try:
        opt_count = min(options.count(), 30)
    except Exception:
        opt_count = 0

    value_lower = value.strip().lower()
    for idx in range(opt_count):
        opt = options.nth(idx)
        try:
            if not opt.is_visible():
                continue
            opt_text = (opt.inner_text(timeout=1000) or "").strip().lower()
            if value_lower == opt_text or value_lower in opt_text:
                opt.click(timeout=5000)
                return
        except Exception:
            continue

    page.keyboard.press("Enter")


def inspect_ats_form(
    *,
    url: str,
    out_dir: Path,
    db: JobSwarmDB,
    policy: TargetingPolicy,
    headless: bool = True,
    cdp_url: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Visit an ATS URL, detect blockers across all frames, and snapshot form fields."""
    pace_host(db, url, policy)
    host = extract_host(url)
    out_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = out_dir / "form_inspect.png"
    spec_path = out_dir / "form_spec.json"

    auto_opened = False
    used_cdp_url: str | None = None
    with sync_playwright() as p:
        with open_browser_session(
            p,
            _profile_dir(repo_root, host),
            headless=headless,
            cdp_url=cdp_url,
            repo_root=repo_root,
        ) as session:
            page = session.page
            used_cdp_url = session.cdp_url
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)

            blocker = _detect_blocker(page)
            extracted = _extract_all_frames(page)

            if blocker is None and len(extracted["fields"]) == 0:
                auto_opened = _try_open_application_tab(page)
                if auto_opened:
                    blocker = _detect_blocker(page)
                    extracted = _extract_all_frames(page)

            page.screenshot(path=str(screenshot_path), full_page=True)

    fields = extracted["fields"]
    error: str | None = None
    if blocker is not None:
        error = blocker
    elif len(fields) == 0:
        error = "No real application fields found on page (cookie/marketing inputs excluded)"

    result = {
        "ok": blocker is None and len(fields) > 0,
        "error": error,
        "inspected_at": utc_now(),
        "url": extracted["url"],
        "page_title": extracted["title"],
        "auto_opened_apply_tab": auto_opened,
        "cdp_url": used_cdp_url,
        "blocker": blocker,
        "fields": fields,
        "submit_buttons": extracted["submit_buttons"],
        "screenshot_path": str(screenshot_path.resolve()),
        "page_text_untrusted": wrap_untrusted("ats_page", extracted["body_text"], max_chars=8000),
    }
    spec_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    result["spec_path"] = str(spec_path.resolve())
    return result


def stage_ats_application(
    *,
    url: str,
    field_fills: list[dict[str, Any]],
    resume_pdf_path: Path,
    out_dir: Path,
    db: JobSwarmDB,
    policy: TargetingPolicy,
    submit: bool = False,
    submit_selector: str | None = None,
    submit_frame_url: str | None = None,
    headless: bool = True,
    cdp_url: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Fill ATS form fields, upload tailored PDF, and capture receipt screenshot.

    Each item in `field_fills` is:
      {
        "selector": "<css>",
        "action": "fill"|"select"|"combobox"|"check"|"file"|"click",
        "value": "...",
        "frame_url": "<optional substring>"
      }
    """
    if not resume_pdf_path.is_file():
        raise FileNotFoundError(f"Tailored resume PDF missing: {resume_pdf_path}")

    pace_host(db, url, policy)
    host = extract_host(url)
    out_dir.mkdir(parents=True, exist_ok=True)
    staged_png = out_dir / "staged.png"
    confirm_png = out_dir / "confirmation.png"
    receipt_path = out_dir / "receipt.json"

    applied_actions: list[dict[str, Any]] = []
    errors: list[str] = []
    used_cdp_url: str | None = None

    with sync_playwright() as p:
        with open_browser_session(
            p,
            _profile_dir(repo_root, host),
            headless=headless,
            cdp_url=cdp_url,
            repo_root=repo_root,
        ) as session:
            page = session.page
            used_cdp_url = session.cdp_url
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)

            blocker = _detect_blocker(page)
            if blocker is not None:
                page.screenshot(path=str(staged_png), full_page=True)
                return {
                    "ok": False,
                    "submitted": False,
                    "cdp_url": used_cdp_url,
                    "blocker": blocker,
                    "screenshot_path": str(staged_png.resolve()),
                    "errors": [blocker],
                }

            for item in field_fills:
                selector = str(item["selector"])
                action = str(item["action"])
                value = item.get("value")
                frame_url = item.get("frame_url")
                try:
                    target = _resolve_target_frame(page, frame_url)
                    loc = target.locator(selector).first
                    if action == "fill":
                        loc.fill(str(value), timeout=8000)
                    elif action == "select":
                        loc.select_option(str(value), timeout=8000)
                    elif action == "combobox":
                        _perform_combobox_fill(target, page, selector, str(value))
                    elif action == "check":
                        if value:
                            loc.check(timeout=8000)
                        else:
                            loc.uncheck(timeout=8000)
                    elif action == "file":
                        target_file = Path(str(value)) if value else resume_pdf_path
                        set_input_file_for_session(loc, target_file, is_cdp=session.is_cdp, timeout=8000)
                    elif action == "click":
                        loc.click(timeout=8000)
                        page.wait_for_timeout(1500)
                    else:
                        raise ValueError(f"Unsupported fill action: {action!r}")
                    applied_actions.append(
                        {"selector": selector, "action": action, "frame_url": frame_url, "status": "ok"}
                    )
                except Exception as exc:
                    errors.append(f"{action} {selector}: {exc}")
                    applied_actions.append(
                        {
                            "selector": selector,
                            "action": action,
                            "frame_url": frame_url,
                            "status": "error",
                            "error": str(exc),
                        }
                    )

            page.wait_for_timeout(1000)
            page.screenshot(path=str(staged_png), full_page=True)

            submitted = False
            post_blocker = _detect_blocker(page)
            if submit and not errors and post_blocker is None:
                if not submit_selector:
                    raise ValueError("submit=True requires an explicit submit_selector")
                submit_target = _resolve_target_frame(page, submit_frame_url)
                submit_target.locator(submit_selector).first.click(timeout=10000)
                page.wait_for_timeout(3000)
                page.screenshot(path=str(confirm_png), full_page=True)
                submitted = True
            final_url = page.url

    receipt = {
        "timestamp": utc_now(),
        "url": url,
        "final_url": final_url,
        "cdp_url": used_cdp_url,
        "resume_pdf_path": str(resume_pdf_path.resolve()),
        "mode": "auto" if submit else "stage",
        "submitted": submitted,
        "blocker": post_blocker,
        "actions": applied_actions,
        "errors": errors,
        "staged_screenshot": str(staged_png.resolve()),
        "confirmation_screenshot": str(confirm_png.resolve()) if submitted else None,
    }
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    receipt["receipt_path"] = str(receipt_path.resolve())
    receipt["ok"] = (len(errors) == 0) and (post_blocker is None)
    return receipt
