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
    llm_provider: str          # rules (default, offline) | ollama (local model, optional)
    ollama_url: str
    ollama_model: str


def settings() -> Settings:
    load_env()
    s = Settings(
        neo4j_uri=os.environ.get("NEO4J_URI", "neo4j://127.0.0.1:7687"),
        neo4j_user=os.environ.get("NEO4J_USER", "neo4j"),
        neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        data_dir=Path(os.environ.get("CRISISGRAPH_DATA", ROOT / "data")),
        processed_dir=Path(os.environ.get("CRISISGRAPH_PROCESSED", ROOT / "data" / "processed")),
        llm_provider=os.environ.get("CRISISGRAPH_LLM", "rules"),
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct"),
    )
    for name, url in (("NEO4J_URI", s.neo4j_uri), ("OLLAMA_URL", s.ollama_url)):
        host = urlparse(url).hostname or ""
        if host not in ("127.0.0.1", "localhost", "::1"):
            # Exercise data never leaves this machine.
            raise SystemExit(f"{name} must point to this machine (127.0.0.1/localhost), got {host!r}")
    return s
