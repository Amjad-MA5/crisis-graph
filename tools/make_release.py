"""Pack the app into one ZIP that runs on another laptop (no Node needed: the built web app is included).

    python tools/make_release.py        ->  release/crisis-graph-<date>.zip

Takes the files known to git (plus new ones that are not ignored) and frontend/dist. Leaves out the pitch, the
archive and anything git ignores, and stops if a value from .env turns up in a file.
"""
from __future__ import annotations

import datetime
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEAVE_OUT = ("pitch/", "docs/archive/")
SECRET_NAMES = ("PASSWORD", "KEY", "TOKEN")


def secrets() -> list[bytes]:
    env = ROOT / ".env"
    if not env.exists():
        return []
    pairs = (line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
    return [v.strip().strip("\"'").encode() for k, v in pairs if any(n in k.upper() for n in SECRET_NAMES) and len(v.strip()) >= 8]


def files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, check=True).stdout.decode("utf-8")
    names = {n for n in out.split("\0") if n and not n.startswith(LEAVE_OUT)}
    found = [ROOT / n for n in names if (ROOT / n).is_file()]
    return sorted(found + [p for p in (ROOT / "frontend" / "dist").rglob("*") if p.is_file()])


def main() -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        print("Build the web app first: cd frontend; npm run build")
        return 1
    target = ROOT / "release" / f"crisis-graph-{datetime.date.today().isoformat()}.zip"
    packed, hidden = files(), secrets()
    leaks = [p.relative_to(ROOT) for p in packed if any(s in p.read_bytes() for s in hidden)]
    if leaks:
        print("Stopped: a password or key from .env is in", *leaks)
        return 1
    target.parent.mkdir(exist_ok=True)
    for old in target.parent.glob("crisis-graph-*.zip"):
        old.unlink()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in packed:
            z.write(p, Path("crisis-graph") / p.relative_to(ROOT))
    print(f"{target.relative_to(ROOT)}: {len(packed)} files, {target.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
