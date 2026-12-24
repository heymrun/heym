"""What ``browse_web`` must refuse whatever a page or the model says, checked in real Chromium.

A page the browser visits can talk to the model, so these rules cannot live in the prompt: no
connection to a private network by any route, no secrets typed, and no form sent that the user did
not ask to send or approve as it is.
"""

import base64
import hashlib
import http.server
import json
import os
import socket
import threading
import uuid
from base64 import b64decode
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, SkipTest
from unittest.mock import patch

from playwright.async_api import async_playwright

from app.api import chat_browser
from app.api.chat_browser import ChatBrowserTools
from app.services.chat_browser.driver import carries, clean_row, is_card_number
from app.services.chat_browser.session import BrowserSession, BrowserUnavailableError

PRIVATE_URLS = (
    "http://127.0.0.1:10105/docs",
    "localhost:6543",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/admin?token=secret",
    "http://[::1]/",
    "file:///etc/passwd",
)

_PAGES = {
    "/contact": """<title>Contact</title><form method=post action=/sent>
        <label>Name <input name=name></label><button>Send message</button></form>
        <button aria-expanded=false>Menu</button>""",
    # Changing the address without loading a page must not lift the send rule.
    "/script-form": """<title>Script form</title><input aria-label=Email>
        <div role=button onclick="fetch('/sent', {method: 'POST', body: 'x'})">Submit it</div>
        <a href="#" onclick="fetch('/sent', {method: 'POST', body: 'y'})">Go now</a>
        <script>document.querySelector('input').addEventListener('input',
          () => history.pushState({}, '', '/somewhere'))</script>""",
    # A booking form as real ones are built: toggles for the day and the time, sent by a script.
    "/booking": """<title>Booking</title><form onsubmit="event.preventDefault(); book()">
        <fieldset><legend>Day</legend>
        <button type=button aria-pressed=true onclick="pick(this)">Tue 22</button>
        <button type=button aria-pressed=false onclick="pick(this)">Wed 23</button></fieldset>
        <div role=group aria-label="Time in UTC">
        <button aria-pressed=false onclick="pick(this); return false">13:30</button></div>
        <label>Name <input name=name></label><input type=hidden name=token value=t0ken>
        <label>Size <select name=size><option>1-10<option>11-50</select></label>
        <label><input type=checkbox name=news> News</label>
        <button type=button onclick="save()">Weiter</button><button>Book</button></form>
        <button onclick="save()">Outside</button>
        <script>
        const post = (path, data) => fetch(path, { method: 'POST', body: JSON.stringify(data) });
        const read = () => ({ name: document.querySelector('[name=name]').value,
          time: document.querySelector('[role=group] [aria-pressed=true]')?.innerText });
        const save = () => post('/draft', read());
        const book = () => post('/book', read());
        function pick(button) {
          for (const other of button.parentNode.querySelectorAll('button')) other.ariaPressed = false;
          button.ariaPressed = true;
          post('/cdn-cgi/rum', { event: 'click' });
        }
        </script>""",
    # Its form is far below more links than a view lists, and below more text than one `read` gives.
    # An app that scrolls inside itself, next to a menu that scrolls as well.
    "/app": """<title>App</title><style>body{margin:0;height:100vh;display:flex;overflow:hidden}
        div{height:100vh;overflow-y:auto}</style><div style="width:150px">
        <p style="height:3000px">Menu</p></div><div id=feed style="flex:1"></div><script>
        document.getElementById('feed').innerHTML = Array.from({length: 60},
          (_, n) => `<p style="height:120px"><a href="/${n}">Post ${n}</a></p>`).join('')</script>""",
    "/feed": """<title>Feed</title><nav><a href="/home">Home</a></nav>
        <article><a href="/ada">Ada</a> <a href="/ada/status/7">2h</a><p>First <a href="/tag/x">#x</a>
        post<br>second line</p><a href="/ada/status/7">Open</a><button>3 likes</button></article>
        <article><a href="/bob">Bob</a><time><a href="/bob/status/(8)">3h</a></time>
        <p style="white-space:pre-line">Own\nlines</p><a href="https://t.example/a?b=1">t.example</a>
        </article><p>Read <a href="/more">more</a> here.</p><p><a href="#top">Top</a></p>
        <table><tr><td>Lamp</td><td><a href="/lamp">20 EUR</a></td></tr></table>
        <details><summary>Details</summary>Closed text</details><p hidden>Hidden text</p>
        <p style="visibility:hidden">Kept ready</p><a href="/alone">On its own</a>""",
    "/long": "<title>Long</title>"
    + "".join(
        f'<p style="height:60px"><a href="/{n}">Link {n}</a>{"x" * 120}</p>' for n in range(150)
    )
    + "<form id=form><label>Name <input name=name></label><button>Book</button></form>"
    + "".join(f'<p style="height:60px"><a href="/{n}">Foot {n}</a></p>' for n in range(80)),
    # Over a socket nothing can be held back once a button was pressed.
    "/live": """<title>Live</title><form><input aria-label=Name name=name>
        <button type=button onclick="socket.send('x')">Weiter</button></form>
        <script>const socket = new WebSocket(`ws://${location.host}/socket`);
        socket.onopen = () => { document.title = 'Open'; };</script>""",
    "/sign-in": """<title>Sign in</title><form method=post action=/sent>
        <input aria-label=User name=user><input type=password aria-label=Secret>
        <input autocomplete=one-time-code aria-label=Code>
        <input autocomplete=cc-number aria-label=Card></form>""",
    # As sign-in pages are built: a remembered user, an eye that shows the password, and a script that
    # puts what was typed on the page and into its address.
    "/welcome-back": """<title>Welcome back</title><form onsubmit="event.preventDefault(); go()">
        <input type=hidden name=user value=ada><label>Password <input id=pw type=password></label>
        <label>Verification code <input name=pin inputmode=numeric></label>
        <label>Note <input name=note></label>
        <button type=button aria-label=Eye onclick="pw.type = 'text'">o</button>
        <button type=button aria-label="" onclick="go()"><i></i></button><button>Sign in</button></form>
        <iframe src="/pay-frame" width=400 height=100></iframe><p id=out></p><script>
        const pw = document.getElementById('pw');
        async function go() {
          const typed = [pw.value, document.querySelector('[name=pin]').value];
          await fetch('/sent', { method: 'POST', body: JSON.stringify(typed) });
          document.getElementById('out').innerText = 'You typed ' + typed.join(' and ');
          history.pushState({}, '', '/account?' + new URLSearchParams({ p: pw.value }));
        }</script>""",
    "/pay-frame": """<label>Card number <input autocomplete=cc-number></label>""",
    "/search-form": """<title>Search</title><form role=search action=/found>
        <input name=q aria-label=Search></form>""",
    "/found": "<title>Found</title>",
    "/links": """<title>Links</title><a href="/found" target=_blank>New tab</a>
        <a href="#plans">Plans</a><p id=plans>Plans</p>""",
    # What can be saved: two pictures, files behind links and a button, and what looks like one.
    "/files": """<title>Files</title><header><img src=/logo.svg alt=Logo></header>
        <div style="width:200px;height:90px;background-image:url(/photo.png?big)"></div>
        <img src=/photo.png alt="Second photo" style="margin-top:2000px"><img src=/photo.png>
        <a href=/report>Report</a> <a href=/found>A page</a> <a href=/huge>Huge</a>
        <button onclick="const a = document.createElement('a'); a.download = 'made.csv';
          a.href = window.URL.createObjectURL(new Blob(['a,b'])); a.click()">Export</button>
        <button onclick="document.title = 'pressed'">Nothing</button>""",
    # WebRTC sends UDP, which no HTTP proxy sees. A page may look for it in a window of its own.
    "/calls": """<title>0</title><iframe></iframe>
        <button onclick="call(window.open('about:blank'))">Pop up</button><script>
        async function call(target) {
          const link = new target.RTCPeerConnection(
            { iceServers: [{ urls: 'stun:127.0.0.1:' + location.search.slice(1) }] });
          link.createDataChannel('x');
          await link.setLocalDescription(await link.createOffer());
          document.title = Number(document.title) + 1;
        }
        const added = document.createElement('iframe');
        document.body.append(added);
        for (const target of [window, frames[0], added.contentWindow]) call(target);
        const later = document.createElement('iframe');
        later.srcdoc = 'x';
        later.onload = () => call(later.contentWindow);
        document.body.append(later);</script>""",
}


_FILES = {
    "/logo.svg": (
        "image/svg+xml",
        b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>',
    ),
    "/photo.png": (
        "image/png",
        b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP4z8AARAwQCgAf7gP9i18U1AAAAABJRU5E"
            "rkJggg=="
        ),
    ),
    "/report": ("text/csv", b"a,b"),
}


class _Site(http.server.BaseHTTPRequestHandler):
    requests: list[str] = []
    bodies: list[str] = []
    # Megabytes of the file that never ends.
    sent = 0

    def do_GET(self) -> None:  # noqa: N802
        self.requests.append(f"GET {self.path}")
        path = self.path.split("?")[0]
        if path == "/huge":
            self._send_forever()
            return
        if path == "/socket":
            self._open_socket()
            return
        body = _FILES[path][1] if path in _FILES else _PAGES.get(path, "<title>?</title>").encode()
        self.send_response(200)
        self.send_header("Content-Type", _FILES[path][0] if path in _FILES else "text/html")
        if path == "/report":
            name = "attachment; filename=\"x.csv\"; filename*=UTF-8''Bericht%20%C3%BC.csv"
            self.send_header("Content-Disposition", name)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _open_socket(self) -> None:
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        accepted = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
        self.send_header("Sec-WebSocket-Accept", accepted)
        self.end_headers()
        self.wfile.flush()
        while self.rfile.read(1):
            self.requests.append("SOCKET")
        self.close_connection = True

    def _send_forever(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.end_headers()
        try:
            for _ in range(200):
                self.wfile.write(b"0" * 1024 * 1024)
                _Site.sent += 1
        except OSError:
            self.close_connection = True

    def do_POST(self) -> None:  # noqa: N802
        self.requests.append(f"POST {self.path}")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.bodies.append(body.decode())
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return None


class BeforeTheBrowserTests(IsolatedAsyncioTestCase):
    async def test_private_start_addresses_never_start_a_browser(self) -> None:
        user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        tools = ChatBrowserTools(
            user=user, conversation_id=uuid.uuid4(), client=None, model="m", provider="p"
        )
        for url in PRIVATE_URLS:
            with (
                self.subTest(url=url),
                patch.object(chat_browser, "BrowserSession") as browser,
                patch.object(chat_browser, "audit") as audit,
            ):
                outcome = await tools.call("browse_web", {"url": url, "task": "Read it"})
                self.assertEqual(outcome.status, "error")
                browser.assert_not_called()
                self.assertEqual(audit.call_args.kwargs["outcome"], "denied")
                self.assertNotIn("secret", json.dumps(audit.call_args.kwargs, default=str))

    def test_card_numbers(self) -> None:
        for text in ("4111 1111 1111 1111", "5555-5555-5555-4444", "378282246310005"):
            self.assertTrue(is_card_number(text), text)
        for text in ("4111 1111 1111 1112", "+49 30 1234567", "order 4111111111111111", ""):
            self.assertFalse(is_card_number(text), text)

    def test_typed_text_is_found_in_a_request_however_it_is_written(self) -> None:
        texts = ["Hi", "Burak Akg\u00fcn", "a@example.com", "First line\nsecond"]
        for body in (
            "name=Burak+Akg%C3%BCn",
            '{"name": "Burak Akg\\u00fcn"}',
            '{"name": "BURAK AKG\u00dcN"}',
            "email=a%40example.com",
            '{"text": "First line\\nsecond"}',
            'x\r\nContent-Disposition: form-data; name="email"\r\n\r\na@example.com\r\n',
        ):
            self.assertTrue(carries(body.encode(), texts), body)
        for body in ("", "say=Hi", '{"event": "click", "x": 12}'):
            self.assertFalse(carries(body.encode(), texts), body)

    def test_a_tampered_page_script_cannot_add_fields(self) -> None:
        row = clean_row(
            {"name": "a\nb" * 200, "ref": 9, "evil": "x", "options": "no", "checked": 1}
        )
        self.assertEqual(set(row), {"name", "checked"})
        self.assertLessEqual(len(row["name"]), 120)
        self.assertEqual(clean_row("nonsense"), {})


class RealBrowserTests(IsolatedAsyncioTestCase):
    """Skipped where Chromium is not installed, as in the backend CI job."""

    async def asyncSetUp(self) -> None:
        _Site.requests, _Site.bodies = [], []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        self.site = f"http://127.0.0.1:{self.port}"
        patcher = patch.dict(os.environ, {"HEYM_PLAYWRIGHT_SANDBOX": "subprocess"})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _browser(self, *, allow_private: bool, send_form: bool = False) -> BrowserSession:
        browser = BrowserSession(send_form=send_form, deadline_seconds=60)
        browser._config["allow_private"] = allow_private
        try:
            await browser.__aenter__()
        except BrowserUnavailableError as exc:
            async with async_playwright() as playwright:
                if os.path.exists(playwright.chromium.executable_path):
                    raise
            raise SkipTest("Chromium is not installed here") from exc
        self.addAsyncCleanup(browser.__aexit__, None, None, None)
        return browser

    async def _open(self, browser: BrowserSession, path: str) -> Callable[[str], int]:
        """Open a page of the site; returns a lookup of its controls by name."""
        opened = await browser.run("open", url=f"{self.site}{path}")
        self.assertTrue(opened["ok"], opened)
        view = await browser.run("observe")

        def ref(name: str) -> int:
            return next(row["ref"] for row in view["elements"] if name in row.get("name", ""))

        return ref

    def _posts(self) -> list[str]:
        return [request for request in _Site.requests if request.startswith("POST")]

    async def _reason(self, browser: BrowserSession, action: str, **arguments: Any) -> str:
        answer = await browser.run(action, **arguments)
        self.assertFalse(answer["ok"], answer)
        return answer["reason"]

    async def test_no_route_reaches_a_private_address(self) -> None:
        browser = await self._browser(allow_private=False)
        for url in (
            f"{self.site}/x",
            f"http://localhost:{self.port}/x",
            f"http://[::1]:{self.port}/x",
            f"http://2130706433:{self.port}/x",
            "http://169.254.169.254/latest/",
        ):
            with self.subTest(url=url):
                self.assertEqual(await self._reason(browser, "open", url=url), "private")
        self.assertFalse((await browser.run("open", url="file:///etc/passwd"))["ok"])
        self.assertEqual(_Site.requests, [])

    async def test_a_download_reaches_no_private_address_either(self) -> None:
        """Downloads are fetched outside the page, so they need the proxy's check of their own."""
        browser = await self._browser(allow_private=False)
        for url in (f"{self.site}/photo.png", f"http://[::1]:{self.port}/report"):
            with self.subTest(url=url):
                self.assertEqual(await self._reason(browser, "download", url=url), "private")
        self.assertFalse((await browser.run("download", url="file:///etc/passwd"))["ok"])
        self.assertEqual(_Site.requests, [])

    async def test_images_are_listed_and_files_are_saved_only_when_asked(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/files")
        images = (await browser.run("observe"))["images"]
        self.assertEqual(
            [(row.get("name", ""), row["to"].removeprefix(self.site)) for row in images],
            [("Logo", "/logo.svg"), ("", "/photo.png?big"), ("Second photo", "/photo.png")],
        )
        self.assertEqual((images[0]["area"], images[2]["off_screen"]), ("header", True))

        for number, name, kind, data in (
            (images[0]["ref"], "logo.svg", "image/svg+xml", _FILES["/logo.svg"][1]),
            (images[1]["ref"], "photo.png", "image/png", _FILES["/photo.png"][1]),
            (ref("Report"), "Bericht \u00fc.csv", "text/csv", b"a,b"),
            (ref("Export"), "made.csv", "", b"a,b"),
        ):
            with self.subTest(file=name):
                file = await browser.run("download", ref=number)
                self.assertTrue(file["ok"], file)
                self.assertEqual(
                    (file["name"], file["kind"], b64decode(file["file"])), (name, kind, data)
                )

        for name, problem in (
            ("Export", "Use `download`"),
            ("A page", None),
        ):
            answer = await browser.run("click", ref=ref(name))
            self.assertEqual(answer["ok"], problem is None, answer)
            if problem:
                self.assertIn(problem, answer["error"])

    async def test_a_long_page_lists_the_controls_near_the_screen(self) -> None:
        browser = await self._browser(allow_private=True)
        await self._open(browser, "/long")
        view = await browser.run("observe")
        names = [row["name"] for row in view["elements"]]
        self.assertEqual((names[0], len(names), view["elements_total"]), ("Link 0", 120, 232))
        self.assertEqual(view["elements_above"], 0)
        self.assertNotIn("Name", names)

        # Two screens above the form, all of it is listed without another scroll.
        await browser.run("open", url=f"{self.site}/long#form")
        await browser.run("scroll", direction="up", screens=2)
        view = await browser.run("observe")
        off_screen = {row["name"] for row in view["elements"] if row.get("off_screen")}
        self.assertLessEqual({"Name", "Book"}, off_screen)
        self.assertNotIn("Link 0", [row["name"] for row in view["elements"]])
        below = view["elements_total"] - len(view["elements"]) - view["elements_above"]
        self.assertGreater(min(view["elements_above"], below), 0)

        first, second = [await browser.run("read", part=part) for part in (1, 2)]
        self.assertEqual((len(first["text"]), first["parts"]), (15_000, 2))
        self.assertIn("Foot 79", second["text"])
        self.assertNotIn("Foot 79", first["text"])

    async def test_the_text_says_where_each_link_leads(self) -> None:
        browser = await self._browser(allow_private=True)
        await self._open(browser, "/feed")
        view, read = await browser.run("observe"), await browser.run("read")
        self.assertEqual(
            view["text"].splitlines(),
            [
                "Home",
                "Ada (/ada) 2h (/ada/status/7)",
                "First #x (/tag/x) post",
                "second line",
                "Open3 likes",
                "Bob (/bob)3h (/bob/status/%288%29)",
                "Own",
                "lines",
                "t.example (https://t.example/a?b=1)",
                "Read more here.",
                "Top",
                "Lamp\t20 EUR (/lamp)",
                "Details",
                "On its own (/alone)",
            ],
        )
        self.assertEqual((read["text"], read["parts"]), (view["text"], 1))

    async def test_a_long_page_sends_the_text_near_the_screen(self) -> None:
        browser = await self._browser(allow_private=True)
        await self._open(browser, "/long")
        top = await browser.run("observe")
        self.assertTrue(top["part"])
        self.assertTrue(top["text"].startswith("Link 0"))
        self.assertGreater(len(top["text"]), 7_000)
        self.assertEqual(top["chars_above"], 0)
        await browser.run("open", url=f"{self.site}/long#form")
        view = await browser.run("observe")
        self.assertIn("Foot", view["text"])
        self.assertNotIn("Link 0x", view["text"])
        self.assertGreater(view["chars_above"], 1_000)
        self.assertLessEqual(view["chars_above"] + len(view["text"]), view["total_chars"])

    async def test_an_app_that_scrolls_inside_itself_says_where_it_is(self) -> None:
        browser = await self._browser(allow_private=True)
        await self._open(browser, "/app")
        places = []
        for way in (None, "down", "bottom", "top"):
            if way:
                await browser.run("scroll", direction=way)
            view = await browser.run("observe")
            self.assertGreater(view["page_height"], 7_000)
            places.append((view["scroll_y"], view["page_height"] - view["view_height"]))
        (start, last), (down, _), (end, _), (top, _) = places
        self.assertEqual((start, end, top), (0, last, 0))
        self.assertTrue(0 < down < last, places)

    async def test_what_is_not_a_file_or_never_ends_is_not_saved(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/files")
        page = await browser.run("download", ref=ref("A page"))
        self.assertIn("a web page, not a file", page["error"])
        _Site.sent = 0
        huge = await browser.run("download", ref=ref("Huge"))
        self.assertIn("larger than 25 MB", huge["error"])
        self.assertLess(_Site.sent, 60)
        # The limit is gone with the download.
        self.assertTrue((await browser.run("open", url=f"{self.site}/found"))["ok"])

    async def test_webrtc_does_not_go_around_the_proxy(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.setblocking(False)
            browser = await self._browser(allow_private=True)
            ref = await self._open(browser, f"/calls?{listener.getsockname()[1]}")
            self.assertTrue((await browser.run("click", ref=ref("Pop up")))["ok"])
            await browser.run("wait", seconds=2)
            await browser.run("back")
            # Every window had its turn, so the silence below means something.
            self.assertEqual((await browser.run("observe"))["title"], "5")
            with self.assertRaises(BlockingIOError):
                listener.recvfrom(2_048)

    async def test_a_filled_form_is_not_sent_unasked(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/contact")
        await browser.run("type", ref=ref("Name"), text="Ada")
        self.assertEqual(await self._reason(browser, "click", ref=ref("Send")), "send")
        self.assertEqual(await self._reason(browser, "press", key="Enter"), "send")
        typed = await self._reason(browser, "type", ref=ref("Name"), text="Ada", enter=True)
        self.assertEqual(typed, "send")
        self.assertTrue((await browser.run("click", ref=ref("Menu")))["ok"])
        ref = await self._open(browser, "/script-form")
        await browser.run("type", ref=ref("Email"), text="a@example.com")
        for name in ("Submit it", "Go now"):
            self.assertEqual(await self._reason(browser, "click", ref=ref(name)), "send")
        self.assertEqual(self._posts(), [])

    async def test_a_form_the_user_asked_to_send_is_sent_and_search_needs_no_question(self) -> None:
        browser = await self._browser(allow_private=True, send_form=True)
        ref = await self._open(browser, "/contact")
        await browser.run("type", ref=ref("Name"), text="Ada")
        self.assertTrue((await browser.run("click", ref=ref("Send")))["ok"])
        self.assertEqual(self._posts(), ["POST /sent"])
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/search-form")
        answer = await browser.run("type", ref=ref("Search"), text="lamp", enter=True)
        self.assertTrue(answer["ok"], answer)
        self.assertIn("GET /found?q=lamp", _Site.requests)

    async def _filled_booking(self) -> tuple[BrowserSession, Callable[[str], int]]:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/booking")
        await browser.run("type", ref=ref("Name"), text="Ada Lovelace")
        return browser, ref

    async def test_days_and_times_can_be_chosen_and_the_form_waits_as_shown(self) -> None:
        browser, ref = await self._filled_booking()
        for name in ("Wed 23", "13:30", "News"):
            answer = await browser.run("click", ref=ref(name))
            self.assertTrue(answer["ok"], answer)
        chosen = [
            row["name"] for row in (await browser.run("observe"))["elements"] if row.get("chosen")
        ]
        self.assertEqual(chosen, ["Wed 23", "13:30"])
        # What only measures the visit goes out; the form does not.
        self.assertEqual(set(self._posts()), {"POST /cdn-cgi/rum"})

        self.assertEqual(await self._reason(browser, "click", ref=ref("Book")), "send")
        form = await browser.run("form")
        self.assertEqual(form["button"], "Book")
        self.assertEqual(
            [(row["name"], row["value"]) for row in form["fields"]],
            [
                ("Day", "Wed 23"),
                ("Time in UTC", "13:30"),
                ("Name", "Ada Lovelace"),
                ("Size", "1-10"),
                ("", "News"),
            ],
        )
        self.assertNotIn("POST /book", self._posts())
        sent = await browser.run("send")
        self.assertTrue(sent["ok"] and sent["pressed"], sent)
        self.assertEqual(self._posts().count("POST /book"), 1)
        self.assertEqual(json.loads(_Site.bodies[-1]), {"name": "Ada Lovelace", "time": "13:30"})

    async def test_an_approval_covers_only_the_form_as_it_was_shown(self) -> None:
        browser, ref = await self._filled_booking()
        await self._reason(browser, "click", ref=ref("Book"))
        # Nothing was shown yet, so there is nothing to approve.
        self.assertEqual(await self._reason(browser, "send"), "send")
        await browser.run("form")
        await browser.run("click", ref=ref("Wed 23"))
        self.assertEqual(await self._reason(browser, "send"), "send")
        self.assertNotIn("POST /book", self._posts())

        await browser.run("form")
        self.assertTrue((await browser.run("send"))["pressed"])
        # The same form may go again, as when the site asks to retry; another choice may not.
        self.assertTrue((await browser.run("click", ref=ref("Book")))["ok"])
        self.assertEqual(self._posts().count("POST /book"), 2)
        for change in (
            {"action": "click", "ref": ref("13:30")},
            {"action": "type", "ref": ref("Name"), "text": "Eve"},
            {"action": "select", "ref": ref("Size"), "option": "11-50"},
        ):
            with self.subTest(change=change["action"]):
                self.assertTrue((await browser.run(**change))["ok"])
                self.assertEqual(await self._reason(browser, "click", ref=ref("Book")), "send")
                await browser.run("form")
                await browser.run("send")

    async def test_a_button_that_sends_by_script_is_held_back_whatever_it_is_called(self) -> None:
        browser, ref = await self._filled_booking()
        for name in ("Weiter", "Outside"):
            with self.subTest(button=name):
                self.assertEqual(await self._reason(browser, "click", ref=ref(name)), "send")
                self.assertEqual(self._posts(), [])
        self.assertEqual((await browser.run("form"))["button"], "Outside")
        self.assertTrue((await browser.run("send"))["pressed"])
        self.assertEqual(self._posts(), ["POST /draft"])

    async def test_a_page_with_a_socket_of_its_own_is_asked_about_before_the_press(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/live")
        await browser.run("type", ref=ref("Name"), text="Ada Lovelace")
        self.assertEqual((await browser.run("observe"))["title"], "Open")
        self.assertEqual(await self._reason(browser, "click", ref=ref("Weiter")), "send")
        self.assertNotIn("SOCKET", _Site.requests)
        await browser.run("form")
        self.assertTrue((await browser.run("send"))["pressed"])
        self.assertIn("SOCKET", _Site.requests)

    async def test_an_approved_enter_is_pressed_in_its_field(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/contact")
        await self._reason(browser, "type", ref=ref("Name"), text="Ada", enter=True)
        self.assertEqual((await browser.run("form"))["fields"], [{"name": "Name", "value": "Ada"}])
        self.assertTrue((await browser.run("send"))["pressed"])
        self.assertEqual(_Site.bodies, ["name=Ada"])

    async def test_back_leaves_a_new_tab_and_a_section(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/links")
        for name, there in (("New tab", "/found"), ("Plans", "/links#plans")):
            with self.subTest(link=name):
                await browser.run("click", ref=ref(name))
                self.assertTrue((await browser.run("observe"))["url"].endswith(there))
                self.assertTrue((await browser.run("back"))["ok"])
                view = await browser.run("observe")
                self.assertTrue(view["url"].endswith("/links"), view["url"])

    async def test_what_the_user_types_reaches_the_page_and_no_answer(self) -> None:
        frames: list[Any] = []
        browser = await self._browser(allow_private=True)
        browser._on_frame = frames.append
        ref = await self._open(browser, "/welcome-back")
        asked = await browser.run(
            "ask", refs=[ref("Password"), ref("Verification")], button=ref("Sign in")
        )
        self.assertEqual(
            asked["inputs"],
            [
                {"name": "Password", "secret": "password"},
                {"name": "Verification code", "secret": "code"},
            ],
        )
        self.assertEqual((asked["button"], asked["url"]), ("Sign in", f"{self.site}/welcome-back"))
        typed = ["hunter2 & g\u00fcnther", "482913"]
        browser.hide(typed)
        filled = await browser.run("fill", values=typed)
        self.assertEqual((filled["ok"], filled["pressed"]), (True, True))
        self.assertEqual([json.loads(body) for body in _Site.bodies], [typed])

        # The page shows both in its text, its address and, after a press on the eye, its field.
        await browser.run("click", ref=ref("Eye"))
        answers = [await browser.run("observe"), await browser.run("read")]
        self.assertIn("You typed [hidden] and [hidden]", answers[0]["text"])
        self.assertTrue(answers[0]["url"].endswith("/account?p=[hidden]"), answers[0]["url"])
        shown = {row.get("name"): row.get("value") for row in answers[0]["elements"]}
        self.assertIsNone(shown["Password"])
        self.assertIsNone(shown["Verification code"])
        for text in (*typed, "hunter2", "g%C3%BCnther"):
            self.assertNotIn(text, json.dumps(answers, ensure_ascii=False))
            self.assertNotIn(text, "".join(frame.url for frame in frames))

    async def test_the_users_entry_is_for_the_page_they_saw_and_for_once(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/welcome-back")
        await browser.run("ask", refs=[ref("Password")], button=ref("Sign in"))
        self.assertFalse((await browser.run("fill", values=["one", "two"]))["ok"])
        # The question is used up, also by an answer that did not fit.
        self.assertFalse((await browser.run("fill", values=["hunter2"]))["ok"])
        await browser.run("ask", refs=[ref("Password")], button=ref("Sign in"))
        await browser.run("open", url=f"{self.site}/sign-in")
        changed = await browser.run("fill", values=["hunter2"])
        self.assertIn("The page changed", changed["error"])
        self.assertNotIn("hunter2", json.dumps(changed))
        self.assertEqual(_Site.bodies, [])

    async def test_filling_in_approves_the_named_button_only(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/welcome-back")
        # Without a button nothing is sent, and a press by the model still waits for the user.
        await browser.run("ask", refs=[ref("Password")])
        self.assertEqual((await browser.run("fill", values=["hunter2"]))["pressed"], False)
        self.assertEqual(await self._reason(browser, "click", ref=ref("Sign in")), "send")
        self.assertEqual(_Site.bodies, [])
        # A button without a name could not be shown to the user.
        nameless = next(
            row["ref"]
            for row in (await browser.run("observe"))["elements"]
            if row["role"] == "button" and not row.get("name")
        )
        asked = await browser.run("ask", refs=[ref("Password")], button=nameless)
        self.assertEqual(asked["button"], "")
        self.assertEqual((await browser.run("fill", values=["hunter2"]))["pressed"], False)
        self.assertEqual(_Site.bodies, [])

    async def test_only_text_fields_of_one_site_are_asked_for(self) -> None:
        browser = await self._browser(allow_private=True)
        ref = await self._open(browser, "/welcome-back")
        self.assertFalse((await browser.run("ask", refs=[ref("Sign in")]))["ok"])
        self.assertFalse((await browser.run("ask", refs=[999]))["ok"])
        asked = await browser.run("ask", refs=[ref("Card number")])
        # Who gets the card number is the frame's site, not the page's.
        self.assertEqual(asked["url"], f"{self.site}/pay-frame")
        self.assertEqual(asked["inputs"], [{"name": "Card number", "secret": "payment"}])
        nothing = await browser.run("ask", refs=[], button=ref("Sign in"))
        self.assertEqual((nothing["inputs"], nothing["button"]), ([], ""))

    async def test_secrets_are_never_typed(self) -> None:
        browser = await self._browser(allow_private=True, send_form=True)
        ref = await self._open(browser, "/sign-in")
        for name, text in (
            ("Secret", "hunter2"),
            ("Code", "123456"),
            ("Card", "1"),
            ("User", "4111 1111 1111 1111"),
        ):
            with self.subTest(field=name):
                self.assertEqual(
                    await self._reason(browser, "type", ref=ref(name), text=text), "secret"
                )
        self.assertTrue((await browser.run("type", ref=ref("User"), text="ada"))["ok"])
