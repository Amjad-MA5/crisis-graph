"""Social media monitoring export and the internal SMS broadcast log (CSV files in social/)."""
from __future__ import annotations

import csv
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent, Party, Recipient
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "social").glob("*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            cols = {c.lower() for c in reader.fieldnames or []}
            is_sms = "audience" in cols
            for n, row in enumerate(reader, start=2):  # line 1 is the header
                row = {k.lower(): (v or "") for k, v in row.items() if k}
                sent = ctx.dt(row.get("timestamp"))
                text = clean_text(row.get("text"))
                rel = path.relative_to(ctx.root).as_posix()
                if is_sms:
                    audience = row.get("audience") or "staff"
                    yield MessageEvent(
                        id=f"sms/{slug(path.stem)}#L{n}", source="sms", kind="message",
                        channel=f"SMS broadcast ({row.get('system') or 'unknown system'})",
                        sent_at=iso(sent), time_quality="exact" if sent else "unknown", text=text,
                        author=Party(raw=row.get("system") or "SMS system", kind="system"),
                        recipients=[Recipient(raw=audience, kind="group", reach="broadcast")],
                        lang=row.get("lang") or guess_lang(text),
                        locator={"file": rel, "line": n}, fields={"audience": audience},
                    )
                else:
                    account = row.get("account") or "unknown"
                    author = ctx.roster.resolve_account(account)
                    official = author.kind == "org"
                    yield MessageEvent(
                        id=f"social/{slug(path.stem)}#L{n}", source="social",
                        kind="publication" if official else "message",
                        channel=f"Social: {row.get('platform') or 'unknown'}",
                        sent_at=iso(sent), time_quality="exact" if sent else "unknown", text=text,
                        author=author,
                        recipients=[Recipient(raw="public", kind="public", reach="public")],
                        lang=row.get("lang") or guess_lang(text),
                        locator={"file": rel, "line": n},
                        fields={"platform": row.get("platform"), "account": account, "official": official},
                    )
