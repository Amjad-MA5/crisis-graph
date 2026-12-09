"""The optional local-model provider: localhost only, schema-validated, grounded, cached. Uses a fake server."""
import json

import pytest

from crisisgraph.llm import OllamaProvider, RulesProvider

TEXT = "Fluvius: ca. 38.000 klanten zonder stroom in Kempen."


class Fake:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def __call__(self, path, payload):
        self.calls += 1
        if path == "/api/tags":
            return {"models": [{"name": "qwen2.5:7b-instruct"}]}
        return {"message": {"content": self.replies.pop(0)}}


def make(tmp_path, replies):
    return OllamaProvider("http://127.0.0.1:11434", "qwen2.5:7b-instruct", tmp_path / "c.sqlite", transport=Fake(replies))


def test_refuses_remote_model_server(tmp_path):
    with pytest.raises(ValueError):
        OllamaProvider("https://api.example.com", "m", tmp_path / "c.sqlite")


def test_valid_grounded_output_is_kept_and_cached(tmp_path):
    good = json.dumps({"claims": [{"subject_text": "Fluvius", "predicate": "customers_affected", "value": "38.000",
                                   "unit": "customers", "modality": "observed", "span": TEXT}]})
    p = make(tmp_path, [good])
    assert p.available()
    out = p.extract({"text": TEXT, "lang": "nl"})
    assert len(out) == 1 and out[0].value == "38.000"
    calls = p.transport.calls
    p.extract({"text": TEXT, "lang": "nl"})          # cached: no new model call
    assert p.transport.calls == calls


def test_invalid_json_is_retried_then_ungrounded_dropped(tmp_path):
    hallucinated = json.dumps({"claims": [{"subject_text": "Fluvius", "predicate": "customers_affected",
                                           "value": "83.000", "unit": "customers", "modality": "observed",
                                           "span": TEXT}]})
    p = make(tmp_path, ["not json", hallucinated])
    assert p.extract({"text": TEXT, "lang": "nl"}) == []       # 83.000 is not in the span


def test_phrase_must_keep_citations_and_add_no_numbers(tmp_path):
    p = make(tmp_path, ["Er zijn 525.000 klanten getroffen.", "Er zijn 525,000 klanten getroffen [1]."])
    assert p.phrase("q", "525,000 customers [1]", [{}], "nl") is None          # dropped [1]
    p2 = make(tmp_path, ["Er zijn 999 klanten [1]."])
    assert p2.phrase("q2", "525,000 customers [1]", [{}], "nl") is None        # new number


def test_rules_provider_is_inert():
    r = RulesProvider()
    assert r.available() and r.extract({"text": TEXT}) == [] and r.phrase("q", "a", [], "en") is None
