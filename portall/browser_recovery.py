"""Verify the system browser and recover Playwright only on demand.
Never open, edit or remove a panel's real browser profile.
"""
import json
import os
import shutil
import subprocess
import sys
import time

SYSTEM = ("/usr/bin/google-chrome-stable", "/usr/bin/google-chrome",
          "/usr/bin/chromium", "/usr/bin/chromium-browser", "/snap/bin/chromium")
RECOVERY = "/data/browser-recovery"
RETRY_SECONDS = 6 * 3600
MIN_FREE = 800 * 1024 * 1024


def _probe_child(kind):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        paths = SYSTEM if kind == "system" else (pw.chromium.executable_path,)
        for path in paths:
            if not os.path.isfile(path):
                continue
            browser = None
            try:
                browser = pw.chromium.launch(executable_path=path, headless=True,
                                             args=["--no-sandbox"], timeout=15000)
                page = browser.new_page()
                page.goto("data:text/html,<p id='probe'>Portall</p>", timeout=5000)
                if page.locator("#probe").inner_text(timeout=5000) == "Portall":
                    print(json.dumps({"path": path, "version": browser.version}))
                    return 0
            except Exception:
                pass
            finally:
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass
    return 1


def probe(kind, root=None):
    """Run a real browser probe in an isolated subprocess."""
    env = dict(os.environ)
    if root is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = root
    try:
        proc = subprocess.run([sys.executable, os.path.abspath(__file__), "--probe", kind],
                              env=env, capture_output=True, text=True, timeout=60)
        if proc.returncode == 0:
            return json.loads(proc.stdout.strip().splitlines()[-1])["path"]
    except (OSError, ValueError, IndexError, KeyError, subprocess.TimeoutExpired):
        pass
    return None


def install(root=None, timeout=600):
    env = dict(os.environ)
    if root is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = root
    try:
        return subprocess.run([sys.executable, "-m", "playwright", "install",
                               "chromium", "--no-shell"], env=env,
                              timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def prepare(say=print, *, force_playwright=False, root=RECOVERY):
    """Return (verified primary, verified fallback). Called once on ARM64
    before any panel starts. A requested fallback does not replace a healthy
    primary for other panels. The download is persistent and rate-limited.
    """
    primary = probe("system")
    if primary and not force_playwright:
        say("Browser recovery: primary browser verified; no download needed")
        return primary, None

    bundled = probe("playwright")
    cached = bundled or (probe("playwright", root) if os.path.isdir(root) else None)
    if cached:
        if not bundled:
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = root
        say("Browser recovery: verified existing Playwright Chromium")
        return primary, cached

    try:
        os.makedirs(root, mode=0o700, exist_ok=True)
        if shutil.disk_usage(root).free < MIN_FREE:
            say("Browser recovery: insufficient free space (need 800 MiB)")
            return primary, None
        marker = os.path.join(root, ".last-attempt")
        now = time.time()
        try:
            last = os.stat(marker).st_mtime
        except FileNotFoundError:
            last = 0
        if last <= now and now - last < RETRY_SECONDS:
            say("Browser recovery: download retry limited to once every six hours")
            return primary, None
        with open(marker, "w", encoding="ascii") as handle:
            handle.write("attempt\n")
    except OSError:
        say("Browser recovery: persistent browser directory is not writable")
        return primary, None

    say("Browser recovery: downloading pinned Playwright Chromium (full browser)")
    if install(root):
        cached = probe("playwright", root)
        if cached:
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = root
            say("Browser recovery: downloaded browser verified")
            return primary, cached
    say("Browser recovery: failed; check internet, available space and browser logs")
    return primary, None


def build():
    if probe("system"):
        print("Browser build: system browser verified; no duplicate Chromium")
        return 0
    if probe("playwright") or (install() and probe("playwright")):
        print("Browser build: fallback browser verified")
        return 0
    print("Browser build: no working browser", file=sys.stderr)
    return 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        sys.exit(_probe_child(sys.argv[2]))
    if sys.argv[1:] == ["--build"]:
        sys.exit(build())
    sys.exit(2)
