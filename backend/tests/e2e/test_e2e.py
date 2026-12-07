"""Desktop browser scenarios served by the real app and a disposable PostgreSQL database."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from playwright.sync_api import Browser, expect, sync_playwright
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.security import SESSION_COOKIE, create_login_session
from app.db.models.enums import UserRole
from app.db.models.user import User

pytestmark = pytest.mark.e2e
BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:5173")


async def create_fixture_login(role: UserRole = UserRole.customer) -> str:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in url.rsplit("/", 1)[-1].lower():
        raise ValueError("Use a disposable test database for browser fixtures.")
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as db, db.begin():
            user = User(
                google_sub=f"browser-test:{uuid4()}",
                name="Browser Fixture",
                email=f"{uuid4()}@example.invalid",
                role=role,
            )
            db.add(user)
            await db.flush()
            return create_login_session(db, user)
    finally:
        await engine.dispose()


def fixture_login(role: UserRole = UserRole.customer) -> str:
    # Synchronous Playwright owns an event loop on the test thread.
    with ThreadPoolExecutor(max_workers=1) as worker:
        return worker.submit(lambda: asyncio.run(create_fixture_login(role))).result()


@pytest.fixture(
    scope="session", params=os.environ.get("E2E_BROWSERS", "chromium").split(",")
)
def browser(request):
    if os.environ.get("RUN_E2E") != "1":
        pytest.skip(
            "Run through make test-e2e against the disposable browser fixture stack."
        )
    with sync_playwright() as playwright:
        application = getattr(playwright, request.param).launch()
        yield application
        application.close()


def test_public_catalog_browsing_and_google_only_login(browser: Browser):
    with browser.new_context(base_url=BASE_URL) as context:
        page = context.new_page()
        page.goto("/items")
        expect(
            page.get_by_role("heading", name="Catalog", exact=False).first
        ).to_be_visible()
        page.goto("/login")
        expect(
            page.get_by_text("Sign in with Google", exact=False).first
        ).to_be_visible()
        expect(page.locator("input[type=password]")).to_have_count(0)


@pytest.fixture
def token():
    return fixture_login()


def test_assistant_confirms_and_saves_explicit_preference(token: str, browser: Browser):
    with browser.new_context(base_url=BASE_URL) as context:
        context.add_cookies([{"name": SESSION_COOKIE, "value": token, "url": BASE_URL}])
        page = context.new_page()
        page.goto("/agent")
        page.get_by_role("textbox", name="Message").fill(
            "remember that I prefer apples"
        )
        page.get_by_role("button", name="Send", exact=True).click()
        expect(page.get_by_text("Review and confirm", exact=False)).to_be_visible()
        page.get_by_role("button", name="Confirm action").click()
        expect(page.get_by_text("Completed.", exact=False)).to_be_visible()
        page.goto("/settings")
        expect(page.get_by_text("I prefer apples", exact=False)).to_be_visible()
        page.get_by_role("button", name="Delete preference").click()
        expect(
            page.get_by_text("No preferences saved yet.", exact=False)
        ).to_be_visible()


def test_browser_checkout_reviews_cost_before_simulated_payment(
    token: str, browser: Browser
):
    from app.db.seed import demo_id

    with browser.new_context(base_url=BASE_URL) as context:
        context.add_cookies([{"name": SESSION_COOKIE, "value": token, "url": BASE_URL}])
        db = context.request
        origin = {"Origin": BASE_URL}
        saved = db.post(
            "/api/v1/addresses",
            headers=origin,
            data={
                "label": "Browser home",
                "line1": "8 Sample Road",
                "city": "Pune",
                "state": "Maharashtra",
                "postal_code": "411001",
            },
        )
        assert saved.ok
        for index in (1, 2):
            product_id = str(demo_id(f"product/{index}/0/0/0"))
            added = db.post(
                "/api/v1/cart",
                headers=origin | {"Idempotency-Key": str(uuid4())},
                data={"product_id": product_id, "quantity": 1},
            )
            assert added.ok
        page = context.new_page()
        page.goto("/checkout")
        page.get_by_role("button", name="Review order", exact=False).click()
        expect(
            page.get_by_text("Payment is simulated", exact=False).first
        ).to_be_visible()
        assert db.get("/api/v1/orders").json()["total"] == 0
        page.get_by_role("button", name="Place order", exact=False).click()
        expect(page.get_by_text("Order placed", exact=False).first).to_be_visible()
        assert len(db.get("/api/v1/orders").json()["items"][0]["fulfillments"]) == 2


@pytest.mark.real_voice
@pytest.mark.skipif(
    os.environ.get("RUN_REAL_VOICE") != "1", reason="Requires local voice weights."
)
def test_browser_hands_free_voice_lifecycle(token: str, tmp_path):
    import wave

    from app.services.voice.tts import get_piper_voice

    voice = get_piper_voice()
    wav = tmp_path / "english-command.wav"
    with wave.open(str(wav), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(voice.config.sample_rate)
        spoken = b"".join(
            chunk.audio_int16_bytes for chunk in voice.synthesize("Show my orders.")
        )
        silence = bytes(voice.config.sample_rate * 3)
        audio.writeframes(silence + spoken + silence)
    with sync_playwright() as playwright:
        application = playwright.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={wav}",
            ]
        )
        try:
            with application.new_context(
                base_url=BASE_URL, permissions=["microphone"]
            ) as context:
                context.add_cookies(
                    [{"name": SESSION_COOKIE, "value": token, "url": BASE_URL}]
                )
                page = context.new_page()
                page.add_init_script("""
                  const acquire = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                  navigator.mediaDevices.getUserMedia = async function (options) {
                    const stream = await acquire(options);
                    window.fixtureTracks = stream.getTracks();
                    return stream;
                  };
                """)
                page.goto("/agent")
                page.get_by_role("button", name="Voice Mode").click()
                page.get_by_role("button", name="Start voice session").click()
                expect(page.get_by_text("No orders found.").first).to_be_visible(
                    timeout=35000
                )
                phase = page.get_by_role("status")
                expect(phase).to_have_text("speaking", timeout=15000)
                expect(phase).to_have_text("listening", timeout=15000)
                page.get_by_role("button", name="End voice session").click()
                expect(page.get_by_text("Microphone is off")).to_be_visible()
                assert page.evaluate(
                    "window.fixtureTracks.every(track => track.readyState === 'ended')"
                )
        finally:
            application.close()


def test_responsive_route_matrix(browser: Browser, token: str):
    from app.db.seed import demo_id

    routes = {
        UserRole.customer: {
            "/": "Stock up",
            "/items": "Catalog",
            f"/items/{demo_id('product/1/0/0/0')}": "Toned Milk",
            "/cart": "Shopping Cart",
            "/checkout": "Checkout",
            "/orders": "Your Orders",
            "/agent": "GroceryGenie Assistant",
            "/settings": "Settings",
        },
        UserRole.seller: {
            "/seller": "Seller Dashboard",
            "/inventory": "Inventory",
            "/analysis": "Sales reports",
            "/fulfillment": "Fulfillment Queue",
            "/agent": "GroceryGenie Assistant",
            "/settings": "Settings",
        },
    }
    out = os.environ.get("GROCERY_VISUAL_DIR")
    seller = fixture_login(UserRole.seller)
    for viewport, theme in (
        (390, "light"),
        (768, "dark"),
        (1440, "light"),
        (1440, "dark"),
    ):
        for role, pages in routes.items():
            with browser.new_context(
                base_url=BASE_URL, viewport={"width": viewport, "height": 900}
            ) as context:
                context.add_init_script(f"localStorage.setItem('theme', '{theme}')")
                context.add_cookies(
                    [
                        {
                            "name": SESSION_COOKIE,
                            "value": seller if role == UserRole.seller else token,
                            "url": BASE_URL,
                        }
                    ]
                )
                page = context.new_page()
                for path, title in pages.items():
                    page.goto(path)
                    main = page.locator("#main-content")
                    expect(main).to_be_visible()
                    if title:
                        import re

                        expect(main.get_by_role("heading", level=1)).to_contain_text(
                            re.compile(title, re.I)
                        )
                    else:
                        expect(
                            main.get_by_text("empty", exact=False).first
                        ).to_be_visible()
                    assert (
                        page.evaluate("document.documentElement.scrollWidth")
                        <= viewport
                    )
                    if out and browser.browser_type.name == "chromium":
                        destination = (
                            Path(out)
                            / f"{role.value}-{path.strip('/').replace('/', '-') or 'home'}-{viewport}-{theme}.png"
                        )
                        page.screenshot(path=destination, animations="disabled")
                if viewport == 390:
                    trigger = page.get_by_role("button", name="Open menu")
                    trigger.focus()
                    page.keyboard.press("Enter")
                    expect(page.get_by_role("dialog")).to_be_visible()
                    page.keyboard.press("Escape")
                    expect(page.get_by_role("dialog")).to_have_count(0)
                    expect(trigger).to_be_focused()


def test_navigation_optics_and_fallback(browser: Browser, token: str, tmp_path):
    with browser.new_context(
        base_url=BASE_URL,
        viewport={"width": 1250, "height": 800},
        device_scale_factor=1,
    ) as context:
        context.add_cookies([{"name": SESSION_COOKIE, "value": token, "url": BASE_URL}])
        page = context.new_page()
        page.goto("/")
        lens = page.locator(".app-nav")
        engine = browser.browser_type.name
        expect(lens).to_have_attribute(
            "data-material", "refractive" if engine == "chromium" else "frosted"
        )
        page.add_style_tag(
            content="""
          .app-shell { min-height: 300vh; }
          .app-shell::before { position: absolute; inset: 0; min-height: 300vh; content: '';
            pointer-events: none; background: repeating-linear-gradient(0deg, #fff 0 7px, #000 7px 19px); }
          .app-nav { --lens-tint: transparent; --lens-highlight: transparent; }
          .app-nav::before { box-shadow: none; }
        """
        )
        box = lens.bounding_box()
        assert box is not None
        target = {key: round(value) for key, value in box.items()}
        out = Path(os.environ.get("GROCERY_VISUAL_DIR", str(tmp_path)))
        out.mkdir(parents=True, exist_ok=True)
        if engine != "chromium":
            page.screenshot(path=out / f"lens-{engine}-fallback.png", clip=target)
            expect(lens.get_by_role("link", name="Assistant")).to_be_visible()
            return
        measurements = []
        for position in (0, 67):
            page.evaluate("(y) => window.scrollTo(0, y)", position)
            page.evaluate(
                "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
            )
            optical = page.screenshot(
                path=out / f"lens-chromium-optical-{position}.png", clip=target
            )
            baseline_rule = page.add_style_tag(
                content=".app-nav::before { backdrop-filter: none !important; }"
            )
            baseline = page.screenshot(
                path=out / f"lens-chromium-baseline-{position}.png", clip=target
            )
            baseline_rule.evaluate("(node) => node.remove()")
            with (
                Image.open(BytesIO(optical)).convert("L") as refracted,
                Image.open(BytesIO(baseline)).convert("L") as unchanged,
            ):
                x = int(target["width"] * 0.24)
                assert (
                    sum(
                        (refracted.getpixel((x, y)) > 128)
                        != (unchanged.getpixel((x, y)) > 128)
                        for y in range(2, 15)
                    )
                    >= 2
                )
                assert (
                    sum(
                        (refracted.getpixel((x, y)) > 128)
                        != (unchanged.getpixel((x, y)) > 128)
                        for y in range(23, 31)
                    )
                    <= 1
                )
                measurements.append([refracted.getpixel((x, y)) for y in range(2, 28)])
        assert measurements[0] != measurements[1]
        fallback_rule = page.add_style_tag(
            content=".app-nav::before { backdrop-filter: blur(15px) !important; }"
        )
        page.screenshot(path=out / "lens-chromium-frosted.png", clip=target)
        fallback_rule.evaluate("(node) => node.remove()")
        page.emulate_media(contrast="more")
        expect(lens).to_have_attribute("data-material", "frosted")
        assert (
            lens.evaluate("(node) => getComputedStyle(node, '::before').backdropFilter")
            == "none"
        )
        expect(lens.get_by_role("link", name="Assistant")).to_be_visible()


def test_microphone_denial_releases_to_text(browser: Browser, token: str):
    with browser.new_context(base_url=BASE_URL) as context:
        context.add_cookies([{"name": SESSION_COOKIE, "value": token, "url": BASE_URL}])
        page = context.new_page()
        page.add_init_script("""
          Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {
            value: () => Promise.reject(new DOMException('Denied', 'NotAllowedError'))
          });
        """)
        page.goto("/agent")
        page.get_by_role("button", name="Voice Mode").click()
        page.get_by_role("button", name="Start voice session").click()
        expect(page.get_by_role("alert")).to_contain_text(
            "Microphone or audio setup failed"
        )
        page.get_by_role("button", name="Text Mode").click()
        expect(page.get_by_role("textbox", name="Message")).to_be_visible()
