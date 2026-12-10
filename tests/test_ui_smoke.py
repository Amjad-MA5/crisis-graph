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
         "actions": "Accountability", "reporting": "Reporting awareness", "handover": "Shift handover",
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
        page.wait_for_selector("text=National Crisis Centre is using an old number", timeout=20000)
        assert page.locator(".tile").count() >= 3
        page.goto("http://127.0.0.1:8000/?s=SYN-2027-S2")
        page.click("text=Guided demo")
        page.click(".demo button:has-text('Pause')")
        for _ in range(7):
            page.click(".demo button:has-text('Next')")
        page.wait_for_selector(".demo h3:has-text('old information')", timeout=10000)
        page.wait_for_selector(".att.conflict:has-text('NCCN')", timeout=15000)
        for word in ("Approve", "Reject", "Send", "Assign"):
            assert page.locator(f"button:text-is('{word}')").count() == 0
        b.close()
        assert not errors, errors


def test_detailed_view_has_no_button_but_opens_by_link():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:
            pytest.skip(f"Edge not available: {exc}")
        page = b.new_page(viewport={"width": 1400, "height": 900})
        page.goto("http://127.0.0.1:8000/")
        page.wait_for_selector(".att", timeout=20000)                 # opens on a moment with something to look at
        assert page.locator("text=Full analysis").count() == 0
        page.goto("http://127.0.0.1:8000/?view=analyst&s=SYN-2027-S2&t=08:40")
        page.wait_for_selector("text=Thu 11 Feb, 08:40", timeout=20000)
        page.click("text=Simple view")
        page.wait_for_selector(".sx-clock b:has-text('08:40')", timeout=20000)
        b.close()


def test_report_shows_loading_until_the_new_language_is_ready():
    """Switching language must never leave the previous version on screen."""
    import time
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:
            pytest.skip(f"Edge not available: {exc}")
        page = b.new_page(viewport={"width": 1400, "height": 900})

        def slow(route):
            time.sleep(1.5)
            route.continue_()
        page.route(lambda u: "/report?" in u and "lang=nl" in u, slow)
        page.goto("http://127.0.0.1:8000/?s=SYN-2027-S2&t=10:31")
        page.wait_for_selector(".bline", timeout=20000)
        page.click("header button:has-text('Reports')")
        page.wait_for_selector(".rep-doc h1:has-text('Management report')", timeout=60000)
        with page.expect_download(timeout=60000) as got:                    # a real PDF, with a name people understand
            page.click(".rep-bar button:has-text('Download PDF')")
        assert got.value.suggested_filename == "Management report - Substation fire 380kV - 2027-02-11 10.31.pdf"
        assert open(got.value.path(), "rb").read(5) == b"%PDF-"
        page.click(".rep-bar button:text-is('NL')")
        page.wait_for_selector(".rep-load:has-text('Dutch')", timeout=1400)
        assert page.locator(".rep-doc").count() == 0 and page.locator(".rep-bar button:has-text('Download')").is_disabled()
        page.wait_for_selector(".rep-doc h1:has-text('Managementrapport')", timeout=60000)
        assert page.locator(".rep-load").count() == 0
        b.close()


@pytest.mark.parametrize("vp", [{"width": 390, "height": 844}, {"width": 1920, "height": 1080}])
def test_grid_and_market_context_card(vp):
    """The card opens, the exercise tab follows the replay clock, public context is opt-in and dated separately."""
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:
            pytest.skip(f"Edge not available: {exc}")
        ctx = b.new_context(viewport=vp, is_mobile=vp["width"] < 500, has_touch=vp["width"] < 500)
        ctx.add_init_script("localStorage.setItem('cg-demo-seen','1'); localStorage.setItem('cg-public','0')")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:8000/?s=SYN-2027-S3&t=12:37")
        page.wait_for_selector(".ctx-card", timeout=20000)
        page.click(".ctx-card")
        page.wait_for_selector(".ctx-panel .clocks div:has-text('2027')", timeout=20000)
        ex_clock = page.locator(".ctx-panel .clocks div").first.inner_text()
        assert "25 Feb 2027" in ex_clock and "12:37" in ex_clock
        page.click(".ctx-panel .seg button:has-text('Public')")
        page.click(".optin .sx-cta")
        page.wait_for_selector(".ctx-panel .clocks div:has-text('Public clock')", timeout=20000)
        page.wait_for_selector(".ctx-panel .ctx-t, .ctx-panel .bad", timeout=30000)
        assert page.locator(".ctx-panel .clocks div").count() == 2                     # both clocks shown
        assert page.evaluate("document.documentElement.scrollWidth") <= vp["width"]
        ctx.close()
        b.close()
        assert not errors, errors
