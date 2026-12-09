"""Browser smoke test of the built web app (Playwright driving the installed Microsoft Edge).
Skipped unless the server is running on 127.0.0.1:8000 and Playwright + Edge are available."""
import urllib.request

import pytest


def _server():
    try:
        return urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2).status == 200
    except Exception:
        return False


pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not _server(), reason="start the app first: python -m crisisgraph.api")

PAGES = {"overview": "Attention feed", "map": "Map", "conflicts": "Conflicting and corrected", "teams": "Team awareness",
         "actions": "Accountability", "reporting": "Reporting awareness", "handover": "Handover brief",
         "ask": "Ask Crisis Graph", "quality": "Data quality"}


def test_pages_render_without_errors():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:
            pytest.skip(f"Edge not available: {exc}")
        page = b.new_page(viewport={"width": 1400, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for hash_, text in PAGES.items():
            page.goto(f"http://127.0.0.1:8000/?view=analyst&s=SYN-2027-S2&t=10:40#{hash_}")
            page.wait_for_selector(f"text={text}", timeout=20000)
            assert page.locator(".exercise").inner_text().startswith("EXERCISE")
            for word in ("Approve", "Reject", "Send", "Assign"):
                assert page.locator(f"button:text-is('{word}')").count() == 0
        page.goto("http://127.0.0.1:8000/?view=analyst&s=SYN-2027-S2&t=10:40#map")
        page.wait_for_selector(".map[data-overlay]", timeout=30000)
        assert int(page.get_attribute(".map", "data-network")) > 4000
        page.goto("http://127.0.0.1:8000/?view=analyst&s=SYN-2027-S2&t=10:53#ask")
        page.fill("input[aria-label=Question]", "How many customers are affected?")
        page.click("form button.primary")
        page.wait_for_selector("text=525,000", timeout=20000)
        b.close()
        assert not errors, errors


def test_simple_view_and_guided_demo():
    """The default one-screen view: key facts, attention items, and the guided demo reaching the NCCN moment."""
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:
            pytest.skip(f"Edge not available: {exc}")
        page = b.new_page(viewport={"width": 1600, "height": 950})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:8000/?s=SYN-2027-S2&t=10:31")
        page.wait_for_selector("text=NCCN uses an old figure", timeout=20000)
        assert page.locator(".tile").count() == 4
        page.goto("http://127.0.0.1:8000/?s=SYN-2027-S2")
        page.click("text=Guided demo")
        page.click(".demo button:has-text('Pause')")
        for _ in range(5):
            page.click(".demo button:has-text('Next')")
        page.wait_for_selector(".demo h3:has-text('old information')", timeout=10000)
        page.wait_for_selector(".att.conflict:has-text('NCCN')", timeout=15000)
        for word in ("Approve", "Reject", "Send", "Assign"):
            assert page.locator(f"button:text-is('{word}')").count() == 0
        b.close()
        assert not errors, errors
