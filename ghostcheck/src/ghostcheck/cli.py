"""Command line: ghostcheck init | auth | sync | import-mbox | serve | status | recompute | demo"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from . import config, tracker
from .db import connect, utcnow
from .stages import STAGE_LABELS, STATUS_LABELS, Stage, Status

OAUTH_HELP = """
Connect Gmail (one-off, about 5 minutes):

  1. Go to https://console.cloud.google.com/ and create a project (any name).
  2. APIs & Services → Library → enable the "Gmail API".
  3. APIs & Services → OAuth consent screen: choose "External", fill in the app name
     and your email, and add yourself as a test user.
  4. IMPORTANT: on the consent screen page, click "Publish app" (In production).
     You do NOT need Google verification for your own account; you'll just see an
     "unverified app" warning when you sign in. In "Testing" mode Google expires
     the sign-in every 7 days.
  5. APIs & Services → Credentials → Create credentials → OAuth client ID →
     Application type "Desktop app". Download the JSON file.
  6. Run:  ghostcheck auth --client-secret /path/to/the/downloaded.json

ghostcheck only requests read-only access (gmail.readonly). Nothing is sent from your account.
"""


def _classifier(settings: config.Settings):
    from .classifier import ClaudeClassifier

    key = config.anthropic_api_key()
    if not key:
        sys.exit("No Anthropic API key. Run `ghostcheck init` or set ANTHROPIC_API_KEY.")
    return ClaudeClassifier(key, settings.model)


def _gmail():
    from .gmail_source import GmailSource, load_credentials

    try:
        return GmailSource(load_credentials(config.token_path()))
    except RuntimeError as exc:
        sys.exit(str(exc))


def cmd_init(args) -> None:
    settings = config.Settings.load()
    settings.save()
    print(f"Config folder: {config.home()}")
    if config.anthropic_api_key():
        print("Anthropic API key: found.")
    else:
        key = getpass.getpass("Anthropic API key (from https://console.anthropic.com, input hidden): ").strip()
        if key:
            config.save_api_key(key)
            print("Saved (readable only by you).")
    print(OAUTH_HELP)


def cmd_auth(args) -> None:
    from .gmail_source import authorize

    src = Path(args.client_secret).expanduser() if args.client_secret else config.client_secret_path()
    if not src.exists():
        print(OAUTH_HELP)
        sys.exit(f"Client secret not found: {src}")
    if src != config.client_secret_path():
        shutil.copy(src, config.client_secret_path())
        os.chmod(config.client_secret_path(), 0o600)
    authorize(config.client_secret_path(), config.token_path())
    print("Gmail connected (read-only). Next: ghostcheck sync")


def run_sync() -> str:
    from .pipeline import sync_gmail

    settings = config.Settings.load()
    conn = connect(config.db_path())
    report = sync_gmail(conn, _gmail(), _classifier(settings), settings)
    conn.close()
    return report.summary()


def cmd_sync(args) -> None:
    print("Syncing… (the first sync reads up to a year of mail and can take a few minutes)")
    print(run_sync())


def cmd_import_mbox(args) -> None:
    from .mbox_source import read_mbox
    from .pipeline import process

    settings = config.Settings.load()
    conn = connect(config.db_path())
    report = process(conn, read_mbox(Path(args.path).expanduser()), _classifier(settings), settings)
    print(report.summary())


def cmd_recompute(args) -> None:
    settings = config.Settings.load()
    conn = connect(config.db_path())
    tracker.recompute_all(conn, settings.presume_threshold)
    print("Recomputed statuses and silence model.")


def cmd_status(args) -> None:
    conn = connect(config.db_path())
    rows = conn.execute("SELECT * FROM applications ORDER BY last_event_at DESC").fetchall()
    if not rows:
        print("No applications yet.")
        return
    now = utcnow()
    print(f"{'Company':28} {'Stage':18} {'Status':18} {'Silent':>6} {'P(alive)':>8}")
    for r in rows:
        from .db import from_iso

        silent = int((now - from_iso(r["last_event_at"])).total_seconds() // 86400)
        p = f"{r['p_alive'] * 100:.0f}%" if r["p_alive"] is not None else "-"
        print(f"{r['company'][:28]:28} {STAGE_LABELS[Stage(r['stage'])]:18} "
              f"{STATUS_LABELS[Status(r['status'])]:18} {silent:>5}d {p:>8}")


def _serve(db_file: Path, settings: config.Settings, sync_fn, host: str, port: int, open_browser: bool) -> None:
    import uvicorn

    from .web.app import create_app

    app = create_app(db_file, settings, sync_fn)
    url = f"http://{host}:{port}"
    print(f"ghostcheck running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


def cmd_serve(args) -> None:
    settings = config.Settings.load()
    sync_fn = None if args.no_sync else run_sync
    if sync_fn and not args.no_background:
        def loop():
            while True:
                try:
                    print(f"[auto-sync] {run_sync()}")
                except SystemExit as exc:
                    print(f"[auto-sync] stopped: {exc}")
                    return
                except Exception as exc:
                    print(f"[auto-sync] failed: {exc}")
                time.sleep(settings.sync_interval_minutes * 60)
        threading.Thread(target=loop, daemon=True).start()
    _serve(config.db_path(), settings, sync_fn, args.host, args.port, not args.no_browser)


def cmd_demo(args) -> None:
    from .classifier import FakeClassifier  # noqa: F401  (demo uses a fake classifier, no API calls)
    from .demo import demo_inbox
    from .pipeline import process

    settings = config.Settings()
    db_file = Path(tempfile.mkdtemp(prefix="ghostcheck-demo-")) / "demo.db"
    conn = connect(db_file)
    emails, clf = demo_inbox(utcnow())
    print(process(conn, emails, clf, settings).summary())
    conn.close()
    _serve(db_file, settings, None, args.host, args.port, not args.no_browser)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="ghostcheck", description="Track job applications from your Gmail.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create config, store API key, show Gmail setup steps").set_defaults(fn=cmd_init)
    a = sub.add_parser("auth", help="connect Gmail (read-only)")
    a.add_argument("--client-secret", help="path to the OAuth client JSON from Google Cloud")
    a.set_defaults(fn=cmd_auth)
    sub.add_parser("sync", help="fetch and classify new mail").set_defaults(fn=cmd_sync)
    m = sub.add_parser("import-mbox", help="import a Google Takeout .mbox file")
    m.add_argument("path")
    m.set_defaults(fn=cmd_import_mbox)
    sub.add_parser("status", help="print applications in the terminal").set_defaults(fn=cmd_status)
    sub.add_parser("recompute", help="refit the silence model and update statuses").set_defaults(fn=cmd_recompute)
    for name, fn, helptext in (("serve", cmd_serve, "open the dashboard (and sync in the background)"),
                               ("demo", cmd_demo, "open the dashboard with fictional sample data")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--host", default="127.0.0.1")
        s.add_argument("--port", type=int, default=8765)
        s.add_argument("--no-browser", action="store_true")
        if name == "serve":
            s.add_argument("--no-sync", action="store_true", help="disable syncing (view only)")
            s.add_argument("--no-background", action="store_true", help="only sync when you click the button")
        s.set_defaults(fn=fn)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
