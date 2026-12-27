"""A value in a browser agent's vault reaches the page it was saved for and nobody else.

No response of the API has it, also not the one that saves it. The models, the chat stream, the trace
and the audit log know its name only. Which website may get it is decided in code, since a page can
talk to the model, and only the owner's runs use what was not shared.
"""

import http.server
import json
import os
import threading
import unittest
import uuid
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs

from cryptography.fernet import Fernet
from fastapi import HTTPException
from playwright.async_api import async_playwright
from sqlalchemy import select

from app.api import browser_vault, chat_browser
from app.api.browser_vault import (
    create_vault_entry,
    delete_vault_entry,
    list_vault_entries,
    update_vault_entry,
)
from app.api.chat_browser import browser_agents_block
from app.config import settings
from app.db.models import BrowserVaultEntry, Credential, CredentialShare, User
from app.models.browser_vault_schemas import VaultEntryCreate, VaultEntryUpdate
from app.services.chat_browser.agents import browser_agent
from app.services.chat_browser.approval import Decision
from app.services.chat_browser.session import BrowserSession, BrowserUnavailableError
from app.services.chat_browser.vault import VaultEntry, VaultError, vault_site
from app.services.encryption import decrypt_text
from tests.test_advisory_browser_agents import RealRunTests as _AgentRuns
from tests.test_advisory_browser_agents import _Database

_PASSWORD = "hunter2 & günther"
_VAT = "DE-811-222-333"


class SiteTests(unittest.TestCase):
    """`linkedin.com` is a base address: https, www, subdomains and every page."""

    def test_whatever_is_entered_becomes_a_base_address(self) -> None:
        for raw in (
            "linkedin.com",
            "www.linkedin.com",
            "https://www.linkedin.com/login",
            "http://LinkedIn.com:443/signin?next=/feed",
            " linkedin.com/ ",
            "",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(vault_site(raw, "https://www.linkedin.com/feed/"), "linkedin.com")
        self.assertEqual(vault_site(" * ", ""), "*")
        self.assertEqual(vault_site("http://localhost:3000/x", ""), "localhost")
        for raw in ("a b", "https://", "exa_.com", "..", ""):
            with self.subTest(raw=raw), self.assertRaises(VaultError):
                vault_site(raw, "")

    def test_only_pages_of_that_website_get_the_value(self) -> None:
        def fits(site: str, page: str, agent: str = "https://linkedin.com") -> bool:
            return VaultEntry("k", "", site, "").fits(page, agent_address=agent)

        for page in (
            "https://linkedin.com",
            "https://www.linkedin.com/login",
            "https://de.linkedin.com/signin?x=1",
            "https://linkedin.com:8443/",
        ):
            self.assertTrue(fits("linkedin.com", page), page)
        for page in (
            "https://evil-linkedin.com/login",
            "https://linkedin.com.evil.example/login",
            "https://evil.example/linkedin.com",
            "https://linkedin.com@evil.example/",
            # Anybody on the way could read it, or have put the page there.
            "http://linkedin.com/login",
            "about:blank",
            "data:text/html,x",
            "",
        ):
            self.assertFalse(fits("linkedin.com", page), page)
        self.assertTrue(fits("*", "https://any.example/"))
        self.assertFalse(fits("*", "http://any.example/"))
        self.assertTrue(fits("intranet", "http://intranet/login", "http://intranet/"))
        self.assertFalse(fits("*", "http://any.example/", "http://intranet/"))
        # A name without a dot does not cover what ends with it.
        self.assertFalse(fits("com", "https://linkedin.com/"))
        self.assertFalse(fits("0.0.1", "https://10.0.0.1/"))
        self.assertTrue(fits("müller.example", "https://www.xn--mller-kva.example/"))


class _Vault(_Database):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        patcher = patch.object(browser_vault, "audit")
        self.vault_audit = patcher.start()
        self.addCleanup(patcher.stop)

    async def _create(self, user: User | None = None, **fields: Any) -> Any:
        async with self.sessions() as db:
            return await create_vault_entry(
                self.shop.id,
                VaultEntryCreate(**{"key": "shop_password", "value": _PASSWORD, **fields}),
                user or self.owner,
                db,
            )

    async def _update(self, entry_id: uuid.UUID, user: User | None = None, **fields: Any) -> Any:
        async with self.sessions() as db:
            return await update_vault_entry(
                self.shop.id,
                entry_id,
                VaultEntryUpdate(**{"key": "shop_password", **fields}),
                user or self.owner,
                db,
            )

    async def _list(self, user: User | None = None) -> list[Any]:
        async with self.sessions() as db:
            return await list_vault_entries(self.shop.id, user or self.owner, db)

    async def _saved(self, entry_id: uuid.UUID) -> BrowserVaultEntry | None:
        async with self.sessions() as db:
            return await db.get(BrowserVaultEntry, entry_id)

    async def _status(self, call: Any) -> int:
        with self.assertRaises(HTTPException) as refused:
            await call
        self.assertNotIn("hunter2", str(refused.exception.detail))
        return refused.exception.status_code


class ApiTests(_Vault):
    async def test_a_value_goes_in_and_never_comes_out(self) -> None:
        created = await self._create(description="Password of the shop")
        listed = await self._list()
        updated = await self._update(created.id, value="new-secret-value", description="d")
        for response in (created, *listed, updated):
            fields = response.model_dump(mode="json")
            self.assertNotIn("value", fields)
            for hidden in ("hunter2", "new-secret-value", "gAAAA"):
                self.assertNotIn(hidden, json.dumps(fields))
        self.assertEqual((listed[0].key, listed[0].site), ("shop_password", "app.shop.example"))
        self.assertEqual(listed[0].description, "Password of the shop")
        row = await self._saved(created.id)
        assert row is not None
        self.assertNotIn("new-secret", row.encrypted_value)
        self.assertEqual(decrypt_text(row.encrypted_value), "new-secret-value")
        # Neither the audit log nor what is printed of a request or an entry has it.
        said = str(self.vault_audit.call_args_list)
        self.assertIn("shop_password", said)
        printed = repr(VaultEntryCreate(key="k", value=_PASSWORD)) + repr(
            VaultEntry("k", "", "*", "token-of-the-row")
        )
        for hidden in ("hunter2", "new-secret-value", "token-of-the-row", "gAAAA"):
            self.assertNotIn(hidden, said + printed)

    async def test_a_blank_value_keeps_the_saved_one(self) -> None:
        created = await self._create()
        for value in ({}, {"value": None}, {"value": ""}, {"value": "  \n\t "}):
            with self.subTest(value=value):
                changed = await self._update(
                    created.id, key="renamed", site="https://www.other.example/login", **value
                )
                self.assertEqual((changed.key, changed.site), ("renamed", "other.example"))
                row = await self._saved(created.id)
                assert row is not None
                self.assertEqual(decrypt_text(row.encrypted_value), _PASSWORD)
        self.assertIn("value_changed=False", str(self.vault_audit.call_args))
        # A new entry has nothing to keep.
        for value in (None, "", "   "):
            self.assertEqual(await self._status(self._create(key="new", value=value)), 422)

    async def test_only_the_owner_opens_the_vault(self) -> None:
        created = await self._create(shared=True)
        await self._add(CredentialShare(credential_id=self.shop.id, user_id=self.invited.id))
        for user in (self.invited, self.outsider):
            async with self.sessions() as db:
                removal = delete_vault_entry(self.shop.id, created.id, user, db)
                self.assertEqual(await self._status(removal), 404)
            self.assertEqual(await self._status(self._list(user)), 404)
            self.assertEqual(await self._status(self._create(user, key="x")), 404)
            self.assertEqual(await self._status(self._update(created.id, user, value="x")), 404)
        self.assertEqual(len(await self._list()), 1)

    async def test_an_entry_is_reached_through_its_own_agent_only(self) -> None:
        created = await self._create()
        other = self._agent("Second", self.owner)
        await self._add(other)
        async with self.sessions() as db:
            body = VaultEntryUpdate(key="moved")
            call = update_vault_entry(other.id, created.id, body, self.owner, db)
            self.assertEqual(await self._status(call), 404)

    async def test_keys_are_unique_and_limits_hold(self) -> None:
        await self._create()
        self.assertEqual(await self._status(self._create()), 409)
        self.assertEqual(await self._status(self._create(key="long", value="x" * 1_001)), 422)
        self.assertEqual(await self._status(self._create(key="s", site="not a site")), 422)
        with patch.object(browser_vault, "MAX_ENTRIES", 1):
            self.assertEqual(await self._status(self._create(key="more")), 409)

    async def test_deleting_the_agent_deletes_its_vault(self) -> None:
        first, second = await self._create(), await self._create(key="vat")
        async with self.sessions() as db:
            await delete_vault_entry(self.shop.id, first.id, self.owner, db)
        self.assertIsNone(await self._saved(first.id))
        async with self.sessions() as db:
            await db.delete(await db.get(Credential, self.shop.id))
            await db.commit()
        self.assertIsNone(await self._saved(second.id))

    async def test_a_value_of_a_lost_key_is_said_and_can_be_entered_again(self) -> None:
        created = await self._create()
        async with self.sessions() as db:
            row = await db.get(BrowserVaultEntry, created.id)
            row.encrypted_value = Fernet(Fernet.generate_key()).encrypt(b"x").decode()
            await db.commit()
        self.assertTrue((await self._list())[0].unreadable)
        async with browser_agent(self.owner.id, "Shop") as agent:
            with self.assertRaisesRegex(VaultError, "cannot be read"):
                agent.vault[0].value()
        self.assertFalse((await self._update(created.id, value="again")).unreadable)


class WhoTests(_Vault):
    async def test_others_use_only_what_was_shared(self) -> None:
        await self._create()
        await self._create(key="vat", value=_VAT, description="Tax number", shared=True)
        await self._add(CredentialShare(credential_id=self.shop.id, user_id=self.invited.id))
        for user, names in ((self.owner, ["shop_password", "vat"]), (self.invited, ["vat"])):
            async with browser_agent(user.id, "Shop") as agent:
                self.assertEqual([entry.key for entry in agent.vault], names)
                self.assertNotIn("gAAAA", repr(agent))
            async with self.sessions() as db:
                block = await browser_agents_block(db, user.id, "@Shop log in")
                team = await browser_agents_block(db, user.id, "@Shop log in", called_only=True)
            self.assertEqual("shop_password" in block, "shop_password" in names)
            self.assertIn("`vat` (Tax number)", block)
            for hidden in (_VAT, "hunter2", "gAAAA"):
                self.assertNotIn(hidden, block)
            self.assertNotIn("vault", team)


class _SignInSite(http.server.BaseHTTPRequestHandler):
    """Asks for a sign-in until it got the right one, and then shows forms that send something."""

    password = _PASSWORD
    posts: list[tuple[str, dict[str, list[str]]]] = []

    def do_GET(self) -> None:  # noqa: N802
        signed_in = "sid=in" in self.headers.get("Cookie", "")
        self._page(_FORMS if signed_in else _SIGN_IN.replace("{error}", ""))

    def do_POST(self) -> None:  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        sent = parse_qs(body)
        _SignInSite.posts.append((self.path, sent))
        if self.path != "/login":
            self._page(f"<title>Sent</title><p>Thank you, {sent}</p>")
        elif sent.get("password") == [self.password]:
            self._page(_FORMS + f"<p>Debug {self.password}</p>", cookie="sid=in; Path=/; HttpOnly")
        else:
            self._page(_SIGN_IN.replace("{error}", f"Wrong: {sent.get('password')}"))

    def _page(self, html: str, cookie: str = "") -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(html.encode())

    def log_message(self, *_args: object) -> None:
        return None


_SIGN_IN = """<title>Sign in</title><p>{error}</p><form method=post action=/login>
<label>E-mail <input name=user></label><label>Password <input type=password name=password></label>
<label><input type=checkbox name=stay> Stay signed in</label><button>Sign in</button></form>"""
_FORMS = """<title>Account</title><p>Orders: 7</p>
<form method=post action=/invoice><label>Tax number <input name=vat></label>
<label>Note <input name=note></label><button>Send</button></form>
<form method=post action=/news><label>Newsletter <input name=mail></label><button>Go</button></form>
<form method=post action=/remove><label>Confirm with your password <input type=password name=pw></label>
<button>Delete account</button></form>
<form method=post action=/new><label>New password <input type=password name=a></label>
<label>Repeat password <input type=password name=b></label><button>Continue</button></form>"""


class RealRunTests(_Vault):
    """The whole tool against a site that asks for a sign-in. Skipped without Chromium."""

    _tools = _AgentRuns._tools
    _run = _AgentRuns._run

    async def asyncSetUp(self) -> None:
        _SignInSite.password, _SignInSite.posts = _PASSWORD, []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SignInSite)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base_url = f"http://127.0.0.1:{server.server_address[1]}/account"
        for patcher in (
            patch.dict(os.environ, {"HEYM_PLAYWRIGHT_SANDBOX": "subprocess"}),
            patch.object(settings, "http_allow_private_urls", True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("audit", "record_llm_trace"):
            patcher = patch.object(chat_browser, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        await super().asyncSetUp()
        try:
            async with BrowserSession(send_form=False, deadline_seconds=30):
                pass
        except BrowserUnavailableError as exc:
            async with async_playwright() as playwright:
                if os.path.exists(playwright.chromium.executable_path):
                    raise
            raise unittest.SkipTest("Chromium is not installed here") from exc
        await self._create()
        await self._create(key="shop_user", value="ada@example.com")
        await self._create(key="vat", value=_VAT, description="Tax number")

    @staticmethod
    def _use(fields: dict[str, str], button: str = "") -> Any:
        """A `use_vault` call for the fields and the button with these labels."""

        def choose(page: str) -> tuple[str, dict]:
            def ref(label: str) -> int:
                controls = [line for line in page.splitlines() if line.startswith("[")]
                line = next(line for line in controls if f'"{label}"' in line)
                return int(line[1 : line.index("]")])

            rows = [{"ref": ref(label), "name": name} for label, name in fields.items()]
            return "use_vault", {"fields": rows, **({"button": ref(button)} if button else {})}

        return choose

    _SIGN_IN = {"E-mail": "shop_user", "Password": "shop_password"}
    _DONE = ("finish", {"status": "done", "answer": "ok"})

    def _paths(self) -> list[str]:
        return [path for path, _ in _SignInSite.posts]

    async def test_it_signs_in_without_a_question_and_nobody_learns_the_password(self) -> None:
        for approval in (True, False):
            with self.subTest(approval=approval):
                _SignInSite.posts.clear()
                async with self.sessions() as db:
                    # Signed out again, as on the first run.
                    row = await db.get(Credential, self.shop.id)
                    row.encrypted_config = self._agent("Shop", self.owner).encrypted_config
                    await db.commit()
                tools = self._tools(
                    [self._use(self._SIGN_IN, "Sign in"), self._DONE], approval=approval
                )
                payload, events = await self._run(tools)
                self.assertEqual((payload["status"], payload["session_saved"]), ("done", True))
                self.assertEqual(
                    _SignInSite.posts,
                    [("/login", {"user": ["ada@example.com"], "password": [_PASSWORD]})],
                )
                self.assertIn("Orders: 7", self.asked[1])
                self.assertFalse([e for e in events if e["type"] == "browser_question"])
                self.assertIn("shop_password", self.asked[0])
                self.assertIn("Tax number", self.asked[0])
                audited = str(self.audit.call_args_list)
                self.assertIn("credential.vault_use", audited)
                everything = json.dumps(
                    [
                        self.asked,
                        payload,
                        events,
                        str(self.record_llm_trace.call_args_list),
                        audited,
                    ],
                    default=str,
                    ensure_ascii=False,
                )
                self.assertIn("Debug [hidden]", everything.replace("\\\\n", " "))
                for hidden in ("hunter2", "günther", "ada@example.com", _VAT, "gAAAA"):
                    self.assertNotIn(hidden, everything)
                shown = json.dumps([self.asked, payload])
                self.assertNotIn("127.0.0.1", shown)

    async def test_a_wrong_password_is_entered_once(self) -> None:
        _SignInSite.password = "changed meanwhile"
        use = self._use(self._SIGN_IN, "Sign in")
        payload, _events = await self._run(self._tools([use, use, self._DONE]))
        self.assertTrue(payload["ok"])
        self.assertEqual(self._paths(), ["/login"])
        self.assertIn("probably wrong", self.asked[2])
        self.assertNotIn("hunter2", json.dumps(self.asked))

    async def test_every_other_form_still_waits_for_its_user(self) -> None:
        async with self.sessions() as db:
            row = await db.get(Credential, self.shop.id)
            row.encrypted_config = self._agent("Shop", self.owner, value="in").encrypted_config
            await db.commit()
        forms = (
            ({"Tax number": "vat"}, "Send", "/invoice"),
            ({"Newsletter": "shop_user"}, "Go", "/news"),
            ({"Confirm with your password": "shop_password"}, "Delete account", "/remove"),
            ({"New password": "shop_password"}, "Continue", "/new"),
        )
        for fields, button, path in forms:
            with self.subTest(path=path):
                _SignInSite.posts.clear()
                payload, _events = await self._run(
                    self._tools([self._use(fields, button), self._DONE])
                )
                self.assertEqual((payload["status"], self._paths()), ("needs_confirmation", []))

        answers = ["declined", "approved"]

        async def decide(_question: Any, _seconds: float, **_options: Any) -> Decision:
            return Decision(answers.pop(0))

        with patch("app.services.chat_browser.approval.Question.wait", decide):
            rounds = [self._use({"Tax number": "vat"}, "Send"), self._DONE]
            payload, events = await self._run(self._tools(rounds[:1], approval=True))
            self.assertEqual((payload["status"], self._paths()), ("not_sent", []))
            question = next(event for event in events if event["type"] == "browser_question")
            # The user sees that the field is filled in, and from where.
            self.assertEqual(
                question["fields"], [{"name": "Tax number", "value": "From the vault"}]
            )
            self.assertNotIn(_VAT, json.dumps(events))
            payload, _events = await self._run(self._tools(rounds, approval=True))
        self.assertEqual(payload["status"], "done")
        self.assertEqual(_SignInSite.posts, [("/invoice", {"vat": [_VAT]})])
        self.assertNotIn(_VAT, json.dumps(self.asked))

    async def test_another_website_gets_nothing_whatever_the_model_says(self) -> None:
        async with self.sessions() as db:
            rows = await db.execute(select(BrowserVaultEntry))
            for row in rows.scalars():
                if row.credential_id == self.shop.id:
                    row.site = "bank.example"
            await db.commit()
        use = self._use(self._SIGN_IN, "Sign in")
        payload, _events = await self._run(self._tools([use, self._DONE]))
        self.assertTrue(payload["ok"])
        self.assertIn("saved for another website", self.asked[1])
        self.assertEqual(_SignInSite.posts, [])
        self.assertNotIn("credential.vault_use", str(self.audit.call_args_list))
