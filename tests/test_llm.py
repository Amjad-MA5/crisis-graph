"""AI providers and the guards around them, tested with fake model servers (no network, no key needed)."""
import io
import json
import urllib.error
from pathlib import Path

import pytest

from crisisgraph.ai_extract import extract as ai_extract
from crisisgraph.ai_extract import validate
from crisisgraph.claims import Extractor
from crisisgraph.grid import Grid
from crisisgraph.llm import GeminiProvider, OllamaProvider, RulesProvider, grounded

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def grid():
    return Grid.load(ROOT / "data" / "grid")


def ev(text, eid="t/1"):
    return {"id": eid, "scenario": "SYN-TEST", "source": "teams", "kind": "message", "channel": "Teams",
            "sent_at": "2027-02-11T10:00:00+01:00", "time_quality": "exact", "text": text, "fields": {},
            "author": {"raw": "P", "kind": "person", "person": "P", "cell": "CCNO", "org": "Elia"}, "recipients": []}


class FakeGemini:
    """Answers generateContent with queued replies; records calls; can fail with HTTP errors."""

    def __init__(self, replies, models=("gemini-2.5-flash", "gemini-2.0-flash-lite", "gemini-2.5-pro")):
        self.replies = list(replies)
        self.models = models
        self.calls = []

    def __call__(self, method, path, body):
        self.calls.append(path)
        if path.startswith("/models?"):
            return {"models": [{"name": f"models/{m}", "supportedGenerationMethods": ["generateContent"]} for m in self.models]}
        r = self.replies.pop(0)
        if isinstance(r, int):
            raise urllib.error.HTTPError("u", r, "err", {}, io.BytesIO(b""))
        return {"candidates": [{"content": {"parts": [{"text": r}]}}]}


def gem(tmp_path, replies, **kw):
    return GeminiProvider("test-key", None, tmp_path / "c.sqlite", transport=FakeGemini(replies, **kw), min_interval=0)


def test_gemini_picks_a_flash_model(tmp_path):
    p = gem(tmp_path, [])
    assert p.model == "gemini-2.5-flash" and p.cloud and p.available()


def test_ai_extraction_is_validated_and_cached(tmp_path, grid):
    events = [ev("Halle-Zuid 150 kV staat terug onder spanning sinds 10u20, zegt de wachtdienst niet.", "t/1"),
              ev("ORES: environ 80.000 clients encore sans courant", "t/2")]
    reply = json.dumps({"claims": [
        {"id": "m1", "predicate": "asset_status", "subject": "Halle-Zuid 150 kV", "value": "in_service",
         "modality": "observed", "span": "Halle-Zuid 150 kV staat terug onder spanning"},
        {"id": "m2", "predicate": "customers_without_power", "scope": "ORES", "value": "80000", "unit": "customers",
         "modality": "observed", "span": "environ 80.000 clients encore sans courant"},
        {"id": "m2", "predicate": "customers_affected", "value": "95000", "unit": "customers", "modality": "observed",
         "span": "environ 80.000 clients"},                                   # invented number -> dropped
        {"id": "m1", "predicate": "asset_status", "subject": "Atlantis 380 kV", "value": "out",
         "modality": "observed", "span": "Halle-Zuid 150 kV"},               # value/asset mismatch -> dropped
        {"id": "m1", "predicate": "fire_status", "subject": "Halle-Zuid", "value": "burning", "modality": "observed",
         "span": "there is a big fire"},                                      # span not in the message -> dropped
    ]})
    p = gem(tmp_path, [reply])
    ex = Extractor(grid, "SYN-TEST", "2027-02-11")
    claims, report = ai_extract(events, [], ex, p)
    got = {(c.predicate, c.value, c.scope) for c in claims}
    assert ("asset_status", "in_service", None) in got
    assert ("customers_without_power", "80000", "ORES") in got
    assert len(claims) == 2 and all("ai-extracted" in c.qualifiers and c.method.startswith("ai:gemini") for c in claims)
    assert report["number not in span"] == 1 and report["span not in message"] == 1
    n = len(p.transport.calls)
    ai_extract(events, [], Extractor(grid, "SYN-TEST", "2027-02-11"), p)   # cached: no new call
    assert len(p.transport.calls) == n


def test_retries_on_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    p = gem(tmp_path, [429, 503, json.dumps({"claims": []})])
    assert p.extract_batch([{"id": "m1", "text": "nothing here"}]) == {}
    assert sum(1 for c in p.transport.calls if ":generateContent" in c) == 3


def test_answer_must_be_grounded(tmp_path):
    ev_ = [{"text": "Fluvius: ca. 120.000 klanten", "who": "Fluvius", "at": "08:30"}]
    good = gem(tmp_path, ["Fluvius reports about 120.000 customers [1]."])
    assert good.answer("how many?", ev_, "en")
    bad = gem(tmp_path / "b", ["Fluvius reports 150,000 customers [1]."])        # number not in evidence
    assert bad.answer("how many?", ev_, "en") is None
    cite = gem(tmp_path / "c", ["Fluvius reports about 120.000 customers [3]."])  # citation out of range
    assert cite.answer("how many?", ev_, "en") is None
    none = gem(tmp_path / "d", ["INSUFFICIENT"])
    assert none.answer("weather?", ev_, "en") is None


def test_draft_keeps_to_the_facts(tmp_path):
    facts = ["Customers affected: 525,000 customers; Confirmed by 4 sources [1]", "Fire: Extinguished [2]"]
    ok = gem(tmp_path, ["525,000 customers were affected [1]; the fire is out [2]."])
    assert ok.draft(facts, "en")
    bad = gem(tmp_path / "b", ["600,000 customers were affected [1]."])
    assert bad.draft(facts, "en") is None


def test_grounded_helper():
    assert grounded("Loss 1.1 GW [1]", "[1] PV loss 1.1 GW", 1)
    assert not grounded("Loss 2.5 GW [1]", "[1] PV loss 1.1 GW", 1)


def test_ollama_refuses_remote_server(tmp_path):
    with pytest.raises(ValueError):
        OllamaProvider("https://api.example.com", "m", tmp_path / "c.sqlite")


def test_rules_provider_is_inert():
    r = RulesProvider()
    assert r.available() and r.extract_batch([{"id": "m1", "text": "x"}]) == {} and r.answer("q", [], "en") is None


def test_translation_keeps_numbers_and_citations(tmp_path):
    """A line whose number or citation changed in translation stays in the original language."""
    lines = ["# Report", "- 525,000 customers affected at 10:00 [1]", "- The loss is 1.9 GW [2]", ""]
    fake = FakeGemini([json.dumps(["# Rapport", "- 525.000 klanten getroffen om 10:00 [1]", "- Het verlies is 2,8 GW [2]"])])
    p = GeminiProvider("k", "gemini-2.5-flash", tmp_path / "c.sqlite", transport=fake, min_interval=0)
    out = p.translate(lines, "nl")
    assert out == ["# Rapport", "- 525.000 klanten getroffen om 10:00 [1]", "- The loss is 1.9 GW [2]", ""]
    assert p.translate(lines, "en") is None and RulesProvider().translate(lines, "nl") is None


def test_ai_percentage_is_not_a_customer_count(grid):
    from collections import Counter
    ex = Extractor(grid, "SYN-TEST", "2027-02-11")
    st = Counter()
    raw = {"predicate": "customers_restored", "value": "55", "unit": "customers", "modality": "observed",
           "span": "~55% of lost load re-supplied"}
    assert validate(raw, ev("~55% of lost load re-supplied"), ex, "ai:test", st) == [] and st["percentage, not a count"] == 1
