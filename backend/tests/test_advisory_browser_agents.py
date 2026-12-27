"""A browser agent's address and cookies reach the sandbox and nobody else.

They are entered in the credential form, so the model, the chat stream, the trace, the audit log and
every listing may know an agent's name and never its cookies. Only people the credential is shared
with may run it. The browser brings its cookies back, and only then is the credential written.
"""

import asyncio
import http.server
import json
import os
import tempfile
import threading
import unittest
import uuid
from http.cookies import SimpleCookie
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from playwright.async_api import async_playwright
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chat_browser
from app.api.chat_browser import ChatBrowserTools, browser_agents_block
from app.api.credentials import list_credentials_by_type
from app.config import settings
from app.db.models import (
    Credential,
    CredentialShare,
    CredentialTeamShare,
    CredentialType,
    Team,
    TeamMember,
    User,
)
from app.services.chat_browser import agents
from app.services.chat_browser.agents import BrowserAgentError, browser_agent, save_session
from app.services.chat_browser.approval import Decision
from app.services.chat_browser.cookies import session_config
from app.services.chat_browser.permission import Permission
from app.services.chat_browser.session import BrowserSession, BrowserUnavailableError
from app.services.chat_progress import ToolProgress
from app.services.credential_catalog import CredentialPromptMode, build_credentials_prompt
from app.services.credential_context import credential_context_value
from app.services.encryption import decrypt_config, encrypt_config
from app.services.llm_trace import LLMTraceContext

_FIRST_TOKEN = "first-token-0123456789"


class _Account(http.server.BaseHTTPRequestHandler):
    """A site with a sign-in that gives a new token with every page, as many do."""

    token = _FIRST_TOKEN
    served = 0
    posts: list[str] = []

    def _signed_in(self) -> bool:
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("sid")
        return cookie is not None and cookie.value == _Account.token

    def do_GET(self) -> None:  # noqa: N802
        signed_in = self._signed_in()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        if signed_in and self.path.startswith("/account"):
            _Account.served += 1
            _Account.token = f"next-token-{_Account.served}-0123456789"
            self.send_header("Set-Cookie", f"sid={_Account.token}; Path=/; HttpOnly")
            self.send_header("Set-Cookie", "theme=dark; Path=/; Max-Age=86400")
            self.send_header("Set-Cookie", "hint=; Path=/")
        self.end_headers()
        if not signed_in:
            self.wfile.write(b"<title>Sign in</title><p>Please sign in</p>")
            return
        # A page that prints the session, as debug pages do.
        self.wfile.write(
            f"""<title>Account</title><p>Orders: 7</p><p>Debug {_Account.token}</p>
            <a href="/account/orders">Orders</a> <button onclick="send('/theme')">Theme</button>
            <button onclick="send('/delete')">Delete account</button>
            <form method=post action=/note><input aria-label=Note name=note><button>Send</button>
            </form>
            <button aria-label="Open control menu for post by Ann"
                onclick="send('/menu')">...</button>
            <button onclick="navigator.clipboard.writeText(
                location.origin + '/posts/7?s={_Account.token}')">Copy link to post</button>
            <script>const send = (path) => fetch(path, {{ method: 'POST' }});</script>
            """.encode()
        )

    def do_POST(self) -> None:  # noqa: N802
        _Account.posts.append(self.path)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return None


class _Database(unittest.IsolatedAsyncioTestCase):
    """An owner with a browser agent, a teammate, someone it is shared with, and an outsider."""

    base_url = "https://app.shop.example/orders"

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.addAsyncCleanup(self.engine.dispose)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for target, value in (
            ("app.services.chat_browser.agents.async_session_maker", self.sessions),
            ("app.services.file_sandbox.workspace.sandbox_root", lambda: Path(folder.name)),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.owner, self.teammate, self.invited, self.outsider = (
            User(email=f"{name}-{uuid.uuid4()}@example.com", hashed_password="x", name=name)
            for name in ("Owner", "Teammate", "Invited", "Outsider")
        )
        self.people = [self.owner, self.teammate, self.invited, self.outsider]
        async with self.sessions() as db:
            db.add_all(self.people)
            await db.flush()
            self.team = Team(name="Sales", creator_id=self.owner.id)
            self.other_team = Team(name="Other", creator_id=self.outsider.id)
            db.add_all([self.team, self.other_team])
            await db.flush()
            db.add_all(
                [
                    TeamMember(team_id=self.team.id, user_id=self.owner.id),
                    TeamMember(team_id=self.team.id, user_id=self.teammate.id),
                    TeamMember(team_id=self.other_team.id, user_id=self.outsider.id),
                ]
            )
            self.shop = self._agent("Shop", self.owner)
            db.add(self.shop)
            await db.commit()
        self.addAsyncCleanup(self._remove)

    async def _remove(self) -> None:
        async with self.sessions() as db:
            await db.execute(delete(Team).where(Team.id.in_([self.team.id, self.other_team.id])))
            await db.execute(delete(User).where(User.id.in_([person.id for person in self.people])))
            await db.commit()

    def _agent(self, name: str, owner: User, value: str = _FIRST_TOKEN) -> Credential:
        cookies = [{"name": "sid", "value": value, "httpOnly": True}]
        return Credential(
            owner_id=owner.id,
            name=name,
            type=CredentialType.browser_session,
            encrypted_config=encrypt_config(
                session_config({"base_url": self.base_url, "cookies": cookies})
            ),
        )

    async def _add(self, *rows: Any) -> None:
        async with self.sessions() as db:
            db.add_all(rows)
            await db.commit()

    async def _stored(self) -> dict:
        async with self.sessions() as db:
            row = await db.get(Credential, self.shop.id)
            assert row is not None
            return decrypt_config(row.encrypted_config)

    async def _value(self) -> str:
        cookies = (await self._stored())["cookies"]
        return next(cookie["value"] for cookie in cookies if cookie["name"] == "sid")

    async def _refused(self, user: User, reference: str) -> str:
        with self.assertRaises(BrowserAgentError) as refused:
            async with browser_agent(user.id, reference):
                self.fail("The agent was handed out")
        return str(refused.exception)


class AccessTests(_Database):
    async def test_an_agent_nobody_shared_is_unknown_to_others(self) -> None:
        async with browser_agent(self.owner.id, "shop") as agent:
            self.assertEqual(agent.cookies[0]["value"], _FIRST_TOKEN)
            self.assertNotIn(_FIRST_TOKEN, repr(agent))
            self.assertNotIn("shop.example", repr(agent))
        for user in (self.teammate, self.invited, self.outsider):
            for reference in ("Shop", str(self.shop.id), str(self.shop.id).upper()):
                refusal = await self._refused(user, reference)
                self.assertIn("no browser agent", refusal)
                self.assertNotIn("shop.example", refusal)
            async with self.sessions() as db:
                self.assertEqual(await browser_agents_block(db, user.id, "@Shop go"), "")

    async def test_a_share_lets_exactly_the_people_it_names_use_it(self) -> None:
        share = CredentialShare(credential_id=self.shop.id, user_id=self.invited.id)
        await self._add(
            share, CredentialTeamShare(credential_id=self.shop.id, team_id=self.team.id)
        )
        for user in (self.invited, self.teammate):
            async with browser_agent(user.id, "@Shop") as agent:
                self.assertEqual(agent.id, self.shop.id)
        await self._refused(self.outsider, str(self.shop.id))
        async with self.sessions() as db:
            await db.execute(delete(CredentialShare))
            await db.execute(delete(TeamMember).where(TeamMember.user_id == self.teammate.id))
            await db.commit()
        for user in (self.invited, self.teammate):
            await self._refused(user, str(self.shop.id))

    async def test_only_browser_agents_can_be_run(self) -> None:
        key = Credential(
            owner_id=self.owner.id,
            name="Key",
            type=CredentialType.openai,
            encrypted_config=encrypt_config({"api_key": "sk-secret"}),
        )
        await self._add(key)
        for reference in ("Key", str(key.id)):
            self.assertNotIn("sk-", await self._refused(self.owner, reference))

    async def test_a_name_picks_one_agent_and_the_users_own_first(self) -> None:
        theirs = [self._agent("Mail", owner) for owner in (self.outsider, self.teammate)]
        await self._add(*theirs)
        await self._add(
            *(CredentialShare(credential_id=one.id, user_id=self.owner.id) for one in theirs)
        )
        self.assertIn("pass the id", await self._refused(self.owner, "Mail"))
        async with browser_agent(self.owner.id, str(theirs[0].id)) as agent:
            self.assertEqual(agent.id, theirs[0].id)
        mine = self._agent("Mail", self.owner)
        await self._add(mine)
        async with browser_agent(self.owner.id, "mail") as agent:
            self.assertEqual(agent.id, mine.id)

    async def test_one_run_at_a_time_and_each_starts_with_what_the_last_one_left(self) -> None:
        async with browser_agent(self.owner.id, "Shop") as agent:
            self.assertIn("at work", await self._refused(self.owner, "Shop"))
            jar = [{**agent.cookies[0], "value": "second"}]
            self.assertTrue(await save_session(agent, jar))
        async with browser_agent(self.owner.id, "Shop") as agent:
            self.assertEqual(agent.cookies[0]["value"], "second")


class SaveTests(_Database):
    async def _save(self, jar: Any, *, meanwhile: Any = None) -> bool:
        async with browser_agent(self.owner.id, "Shop") as agent:
            if meanwhile is not None:
                await meanwhile()
            return await save_session(agent, jar)

    async def test_nothing_empty_replaces_a_session(self) -> None:
        sid = {"name": "sid", "domain": "app.shop.example", "path": "/"}
        for jar in (
            [],
            None,
            [{**sid, "value": ""}],
            [{**sid, "value": None}],
            [{**sid, "value": "x", "domain": "ads.example"}],
        ):
            with self.subTest(jar):
                self.assertFalse(await self._save(jar))
                self.assertEqual(await self._value(), _FIRST_TOKEN)

    async def test_what_the_owner_entered_during_a_run_stays(self) -> None:
        async def renew() -> None:
            async with self.sessions() as db:
                row = await db.get(Credential, self.shop.id)
                assert row is not None
                row.encrypted_config = self._agent("x", self.owner, "entered").encrypted_config
                await db.commit()

        jar = [{"name": "sid", "value": "from-the-run", "domain": "app.shop.example", "path": "/"}]
        self.assertFalse(await self._save(jar, meanwhile=renew))
        self.assertEqual(await self._value(), "entered")

    async def test_a_deleted_agent_does_not_come_back(self) -> None:
        async def remove() -> None:
            async with self.sessions() as db:
                await db.execute(delete(Credential).where(Credential.id == self.shop.id))
                await db.commit()

        jar = [{"name": "sid", "value": "x", "domain": "app.shop.example", "path": "/"}]
        self.assertFalse(await self._save(jar, meanwhile=remove))
        async with self.sessions() as db:
            left = await db.execute(select(Credential.id).where(Credential.id == self.shop.id))
            self.assertIsNone(left.scalar_one_or_none())


class NamesOnlyTests(_Database):
    async def test_the_model_and_the_listings_get_no_value(self) -> None:
        async with self.sessions() as db:
            prompt = await build_credentials_prompt(
                db, self.owner.id, CredentialPromptMode.ASK_AND_LINK
            )
            prompt += await browser_agents_block(db, self.owner.id, "@shop: list my orders")
            listed = await list_credentials_by_type(
                CredentialType.browser_session, current_user=self.owner, db=db
            )
            row = await db.get(Credential, self.shop.id)
            assert row is not None
            value = await credential_context_value(row, decrypt_config(row.encrypted_config))
        self.assertIn("The message calls @Shop", prompt)
        self.assertNotIn("shop.example", prompt)
        self.assertIsNone(value)
        for shown in (prompt, listed[0].model_dump_json()):
            self.assertNotIn(_FIRST_TOKEN, shown)
            self.assertNotIn('"sid"', shown)

    async def test_a_conversation_with_a_team_hears_only_of_the_agent_that_is_called(self) -> None:
        await self._add(self._agent("Private bank", self.owner))
        async with self.sessions() as db:
            block = await browser_agents_block(db, self.owner.id, "@Shop go", called_only=True)
            quiet = await browser_agents_block(db, self.owner.id, "Who are you?", called_only=True)
        self.assertIn("calls @Shop", block)
        self.assertNotIn("Private bank", block)
        self.assertEqual(quiet, "")
        for team, told in ((None, True), (uuid.uuid4(), False)):
            tools = ChatBrowserTools(
                user=self.owner,
                conversation_id=uuid.uuid4(),
                client=None,
                model="gpt-4o-mini",
                provider="OpenAI",
                team_id=team,
            )
            outcome = await tools.call("browse_web", {"task": "Go", "agent": "Nobody"})
            self.assertIn("no browser agent called", outcome.result)
            self.assertEqual("Private bank" in outcome.result, told)

    async def test_the_longest_name_is_the_one_that_is_called(self) -> None:
        await self._add(self._agent("Shop admin", self.owner), self._agent("A.B", self.owner))
        async with self.sessions() as db:
            for message, called in (
                ("@Shop admin, go", ["Shop admin"]),
                ("@shop go, then @A.B", ["Shop", "A.B"]),
                ("mail me@Shop or @Shopping or @AxB", []),
            ):
                block = await browser_agents_block(db, self.owner.id, message)
                for name in ("Shop admin", "Shop", "A.B"):
                    self.assertEqual(f"calls @{name}:" in block, name in called, (message, name))


class RealRunTests(_Database):
    """The whole tool against a site with a sign-in. Skipped where Chromium is not installed."""

    async def asyncSetUp(self) -> None:
        _Account.token, _Account.served, _Account.posts = _FIRST_TOKEN, 0, []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Account)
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

    def _tools(self, rounds: list[Any], *, approval: bool = False) -> ChatBrowserTools:
        self.asked: list[str] = []
        self.cancel = Event()

        def create(**kwargs: Any) -> Any:
            self.asked.append(json.dumps(kwargs["messages"]))
            step = rounds.pop(0)
            name, arguments = step(kwargs["messages"][-1]["content"]) if callable(step) else step
            call = MagicMock(id="call")
            call.function.name, call.function.arguments = name, json.dumps(arguments)
            return MagicMock(
                choices=[MagicMock(message=MagicMock(content=None, tool_calls=[call]))],
                usage=MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )

        client = MagicMock()
        client.chat.completions.create.side_effect = create
        return ChatBrowserTools(
            user=self.owner,
            conversation_id=uuid.uuid4(),
            client=client,
            model="gpt-4o-mini",
            provider="OpenAI",
            cancel_event=self.cancel,
            trace_context=LLMTraceContext(
                user_id=self.owner.id, credential_id=uuid.uuid4(), session_id="c"
            ),
            approval=approval,
        )

    async def _run(self, tools: ChatBrowserTools, **arguments: Any) -> tuple[dict, list[dict]]:
        events: list[dict] = []
        progress = ToolProgress()
        progress.emit = progress.emit_latest = events.append  # type: ignore[method-assign]
        outcome = await tools.call(
            "browse_web",
            {"task": "How many orders?", "agent": "Shop", **arguments},
            progress=progress,
        )
        return json.loads(outcome.result), events

    @staticmethod
    def _press(name: str) -> Any:
        def choose(page: str) -> tuple[str, dict]:
            line = next(line for line in page.splitlines() if f'"{name}"' in line)
            return "click", {"ref": int(line[1 : line.index("]")])}

        return choose

    async def test_a_run_is_signed_in_and_the_session_it_ends_with_is_saved(self) -> None:
        finish = ("finish", {"status": "done", "answer": "7 orders"})
        for number in range(1, 3):
            tools = self._tools([self._press("Orders"), finish])
            payload, events = await self._run(tools)
            self.assertEqual((payload["status"], payload["session_saved"]), ("done", True), payload)
            self.assertIn("Orders: 7", self.asked[0])
            # The site gave a new token with each page; the last one is what the next run needs.
            self.assertEqual(_Account.served, number * 2)
            cookies = {cookie["name"]: cookie for cookie in (await self._stored())["cookies"]}
            self.assertEqual(cookies["sid"]["value"], _Account.token)
            self.assertEqual(cookies["theme"]["value"], "dark")
            self.assertNotIn("hint", cookies)
            everything = json.dumps(
                [
                    self.asked,
                    payload,
                    events,
                    str(self.record_llm_trace.call_args_list),
                    str(self.audit.call_args_list),
                ],
                default=str,
            )
            self.assertIn("[hidden]", everything)
            self.assertNotIn("token-", everything)
            # The website is for the browser and the audit trail, not for a model.
            steps = [event for event in events if event["type"] == "browser_step"]
            self.assertNotIn("127.0.0.1", json.dumps([self.asked, payload, steps]))
            self.assertNotIn("127.0.0.1", str(self.record_llm_trace.call_args_list))
            self.assertIn("127.0.0.1", str(self.audit.call_args_list))

    async def test_an_expired_session_is_said_and_costs_nothing(self) -> None:
        _Account.token = "somebody-signed-out-0123456789"
        tools = self._tools([("finish", {"status": "failed", "answer": "It asks for a sign-in."})])
        payload, _events = await self._run(tools)
        self.assertFalse(payload["ok"])
        self.assertIn("update this browser agent", payload["next"])
        self.assertEqual(await self._value(), _FIRST_TOKEN)

    async def test_a_stopped_run_saves_the_session_too(self) -> None:
        def stop(_page: str) -> tuple[str, dict]:
            self.cancel.set()
            return "wait", {"seconds": 0.2}

        await self._run(self._tools([stop]))
        self.assertEqual(await self._value(), _Account.token)
        self.assertNotEqual(await self._value(), _FIRST_TOKEN)

        waiting, loop = asyncio.Event(), asyncio.get_running_loop()

        def hang(_page: str) -> tuple[str, dict]:
            loop.call_soon_threadsafe(waiting.set)
            return "wait", {"seconds": 5}

        task = asyncio.create_task(self._run(self._tools([hang])))
        await waiting.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(await self._value(), _Account.token)

    async def test_it_stays_on_its_own_website(self) -> None:
        payload, _events = await self._run(self._tools([]), url="https://evil.example/")
        self.assertIn("its own website", payload["error"])
        self.assertEqual(self.asked, [])

    async def test_what_acts_in_the_account_waits_for_the_user(self) -> None:
        finish = ("finish", {"status": "done", "answer": "ok"})
        press = self._press("Delete account")
        payload, _events = await self._run(self._tools([press, finish]))
        self.assertEqual((payload["status"], _Account.posts), ("needs_confirmation", []))
        self.assertIn("send_form true", payload["next"])

        # The keyboard is no way around it: the button is the third control Tab reaches.
        keys = [("press", {"key": key}) for key in ("Tab", "Tab", "Tab", "Enter")]
        payload, _events = await self._run(self._tools([*keys, finish]))
        self.assertEqual((payload["status"], _Account.posts), ("needs_confirmation", []))

        payload, _events = await self._run(self._tools([self._press("Theme"), finish]))
        self.assertEqual((payload["status"], _Account.posts), ("done", ["/theme"]))

        _Account.posts.clear()
        payload, _events = await self._run(self._tools([press, finish]), send_form=True)
        self.assertEqual((payload["status"], _Account.posts), ("done", ["/delete"]))

    async def test_a_post_menu_asks_nothing_and_a_copied_link_reaches_the_model(self) -> None:
        finish = ("finish", {"status": "done", "answer": "ok"})
        menu = self._press("Open control menu for post by Ann")
        copy = self._press("Copy link to post")
        payload, _events = await self._run(self._tools([menu, copy, finish]))
        self.assertEqual((payload["status"], _Account.posts), ("done", ["/menu"]), payload)
        self.assertIn("copied this to the clipboard", self.asked[-1])
        self.assertIn("/posts/7?s=[hidden]", self.asked[-1])
        self.assertNotIn("127.0.0.1", self.asked[-1])

    async def test_the_user_is_shown_the_button_and_it_covers_nothing_else(self) -> None:
        finish = ("finish", {"status": "done", "answer": "ok"})
        answers = ["declined", "approved", "approved", "declined"]

        async def decide(_question: Any, _seconds: float, **_options: Any) -> Decision:
            return Decision(answers.pop(0), "")

        note, press = self._note, self._press("Delete account")
        with patch("app.services.chat_browser.approval.Question.wait", decide):
            payload, events = await self._run(self._tools([press], approval=True))
            self.assertEqual((payload["status"], _Account.posts), ("not_sent", []))
            question = next(event for event in events if event["type"] == "browser_question")
            self.assertEqual((question["button"], question["fields"]), ("Delete account", []))

            payload, _events = await self._run(self._tools([press, finish], approval=True))
            self.assertEqual((payload["status"], _Account.posts), ("done", ["/delete"]))

            # Approving the button does not approve the note that waits beside it.
            _Account.posts.clear()
            payload, _events = await self._run(
                self._tools([note, press, self._press("Send")], approval=True)
            )
            self.assertEqual((payload["status"], _Account.posts), ("not_sent", ["/delete"]))
        self.assertEqual(answers, [])

    @staticmethod
    def _note(page: str) -> tuple[str, dict]:
        line = next(line for line in page.splitlines() if '"Note"' in line)
        return "type", {"ref": int(line[1 : line.index("]")]), "text": "Hello there"}

    async def test_auto_approve_acts_and_sends_only_when_the_users_words_allow_it(self) -> None:
        finish = ("finish", {"status": "done", "answer": "ok"})
        waited: list[str] = []

        async def nobody(_question: Any, _seconds: float, **_options: Any) -> Decision:
            waited.append("asked")
            return Decision("declined")

        rounds = [self._press("Delete account"), self._note, self._press("Send"), finish]
        for allowed, status, asked in ((False, "not_sent", ["asked"]), (True, "done", [])):
            with (
                self.subTest(allowed=allowed),
                patch("app.services.chat_browser.approval.Question.wait", nobody),
                patch(
                    "app.api.chat_browser.allowed_in_words",
                    AsyncMock(return_value=Permission(allowed)),
                ) as read,
            ):
                waited.clear()
                _Account.posts.clear()
                payload, events = await self._run(self._tools(list(rounds), approval=True))
                self.assertEqual((payload["status"], waited), (status, asked), payload)
                # The site's address is not in the request.
                self.assertEqual(read.await_args.args[3], 'browser agent "Shop"')
                sent = [e["button"] for e in events if e.get("auto")]
                self.assertEqual(sent, ["Delete account", "Send"] if allowed else [])
                self.assertEqual(len(_Account.posts), len(sent))


class BusyTests(unittest.TestCase):
    def test_the_lock_comes_back(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("app.services.file_sandbox.workspace.sandbox_root", lambda: Path(folder)),
        ):
            one = uuid.uuid4()
            for _ in range(2):
                with agents._agent_lock(one) as first, agents._agent_lock(one) as second:
                    self.assertEqual((first, second), (True, False))
                    with agents._agent_lock(uuid.uuid4()) as other:
                        self.assertTrue(other)


if __name__ == "__main__":
    unittest.main()
