"""Settings from environment variables, with a local .env file (git-ignored) as fallback."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class Settings:
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    neo4j_database: str
    data_dir: Path
    processed_dir: Path
    llm_provider: str          # rules (no AI) | gemini (cloud) | ollama (local model)
    ollama_url: str
    ollama_model: str
    gemini_api_key: str
    gemini_model: str
    live_dir: Path             # live incidents: one folder per incident (see crisisgraph/live.py)
    ingest_token: str          # required header for POST /api/live/... (empty = ingest API disabled)
    live_poll_s: float
    public_mode: str           # off | fixture (synthetic, offline) | elia (Elia Open Data) — grid & market context
    news_feeds: list[str]      # configured https RSS/Atom feeds for news fact-checking (empty = not configured)


def settings() -> Settings:
    load_env()
    s = Settings(
        neo4j_uri=os.environ.get("NEO4J_URI", "neo4j://127.0.0.1:7687"),
        neo4j_user=os.environ.get("NEO4J_USER", "neo4j"),
        neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        data_dir=Path(os.environ.get("CRISISGRAPH_DATA", ROOT / "data")),
        processed_dir=Path(os.environ.get("CRISISGRAPH_PROCESSED", ROOT / "data" / "processed")),
        llm_provider=os.environ.get("CRISISGRAPH_LLM", "rules").strip().lower(),
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "qwen2.5:3b-instruct"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        gemini_model=os.environ.get("GEMINI_MODEL", "").strip(),
        live_dir=Path(os.environ.get("CRISISGRAPH_LIVE", ROOT / "live")),
        ingest_token=os.environ.get("CRISISGRAPH_INGEST_TOKEN", "").strip(),
        live_poll_s=float(os.environ.get("CRISISGRAPH_LIVE_POLL", "5")),
        public_mode=os.environ.get("CRISISGRAPH_PUBLIC", "fixture").strip().lower(),
        news_feeds=[u.strip() for u in os.environ.get("CRISISGRAPH_NEWS_FEEDS", "").split(",") if u.strip()],
    )
    if s.public_mode not in ("off", "fixture", "elia"):
        raise SystemExit("CRISISGRAPH_PUBLIC must be off, fixture or elia")
    # Internal services must be on this machine or an explicitly allowed private host (e.g. the
    # 'neo4j' container in docker-compose). Gemini is the only external service, and only when chosen.
    allowed = {"127.0.0.1", "localhost", "::1"} | {h.strip() for h in os.environ.get(
        "CRISISGRAPH_ALLOWED_HOSTS", "").split(",") if h.strip()}
    for name, url in (("NEO4J_URI", s.neo4j_uri), ("OLLAMA_URL", s.ollama_url)):
        host = urlparse(url).hostname or ""
        if host not in allowed:
            raise SystemExit(f"{name} must point to this machine or CRISISGRAPH_ALLOWED_HOSTS, got {host!r}")
    return s
