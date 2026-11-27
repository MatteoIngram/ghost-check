"""Paths and user settings. Everything lives under ~/.ghostcheck (override with GHOSTCHECK_HOME)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def home() -> Path:
    p = Path(os.environ.get("GHOSTCHECK_HOME", Path.home() / ".ghostcheck")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return home() / "ghostcheck.db"


def client_secret_path() -> Path:
    return home() / "client_secret.json"


def token_path() -> Path:
    return home() / "token.json"


def api_key_path() -> Path:
    return home() / "anthropic_key"


@dataclass
class Settings:
    model: str = "claude-haiku-5-5"
    presume_threshold: float = 0.10      # mark presumed rejected when P(alive) drops below this
    min_confidence: float = 0.70         # classifications below this go to the review queue
    sync_interval_minutes: int = 15
    initial_lookback_days: int = 365
    store_snippets: bool = True          # keep a 300-char snippet per email for the timeline

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        p = home() / "config.toml"
        if p.exists():
            data = tomllib.loads(p.read_text())
            valid = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in valid:
                    setattr(s, k, v)
        return s

    def save(self) -> None:
        lines = []
        for k, v in asdict(self).items():
            if isinstance(v, bool):
                lines.append(f"{k} = {'true' if v else 'false'}")
            elif isinstance(v, str):
                lines.append(f'{k} = "{v}"')
            else:
                lines.append(f"{k} = {v}")
        (home() / "config.toml").write_text("\n".join(lines) + "\n")


def anthropic_api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    p = api_key_path()
    return p.read_text().strip() if p.exists() else None


def save_api_key(key: str) -> None:
    p = api_key_path()
    p.write_text(key.strip() + "\n")
    os.chmod(p, 0o600)
