"""Deployment regression tests. Never touch the project's data directory or live database."""

import asyncio
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import register_account, router
from app.bootstrap_admin import BootstrapError, create_first_admin
from app.config import Settings, settings
from app.db.models import User
from app.deployment import KEYS, StartupError, read_keys, resolve_keys
from app.models.schemas import UserCreate
from app.services.auth import verify_password
from tests.isolated_postgres import create_isolated_database


class GeneratedKeyTests(TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / ".heym-secrets"
        self.enterContext(patch.dict(os.environ, {key: "" for key in KEYS}))

    def test_persist_only_generated_keys_and_honor_overrides(self) -> None:
        os.environ["SECRET_KEY"] = "explicit"
        generated = resolve_keys(self.path, fresh=True)
        self.assertEqual(list(generated), ["ENCRYPTION_KEY"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(resolve_keys(self.path, fresh=False), generated)
        os.environ["ENCRYPTION_KEY"] = "override"
        self.assertEqual(resolve_keys(self.path, fresh=False), {})
        self.assertEqual(read_keys(self.path), generated)
        del os.environ["SECRET_KEY"]
        with self.assertRaises(StartupError):
            resolve_keys(self.path, fresh=True)

    def test_generated_secrets_cannot_share_a_process_with_sandbox_code(self) -> None:
        for sandbox in (
            "HEYM_PYTHON_TOOL_SANDBOX",
            "HEYM_PLAYWRIGHT_SANDBOX",
            "HEYM_MCP_STDIO_SANDBOX",
        ):
            with (
                self.subTest(sandbox=sandbox),
                patch.dict(os.environ, {"HEYM_AUTO_GENERATE_KEYS": "true", sandbox: "subprocess"}),
                self.assertRaisesRegex(ValidationError, "requires isolated sandboxes"),
            ):
                Settings(secret_key="s" * 40, encryption_key="e" * 40)

    def test_existing_database_or_files_prevent_regeneration(self) -> None:
        with self.assertRaises(StartupError):
            resolve_keys(self.path, fresh=False)
        (self.path.parent / "files").mkdir()
        (self.path.parent / "files" / "existing").touch()
        with self.assertRaises(StartupError):
            resolve_keys(self.path, fresh=True)
        self.assertFalse(self.path.exists())

    def test_refuse_unsafe_or_invalid_files_without_disclosure(self) -> None:
        resolve_keys(self.path, fresh=True)
        self.path.chmod(0o644)
        with self.assertRaises(StartupError):
            resolve_keys(self.path, fresh=True)
        self.path.chmod(0o600)
        self.path.write_text("invalid-sensitive-value")
        with self.assertRaises(StartupError) as error:
            resolve_keys(self.path, fresh=True)
        self.assertNotIn("sensitive-value", str(error.exception))
        other = self.path.with_name("other")
        self.path.rename(other)
        self.path.symlink_to(other)
        with self.assertRaises(StartupError):
            resolve_keys(self.path, fresh=True)


class FirstAdminTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.db = await create_isolated_database(self)
        self.addAsyncCleanup(self.db.drop)
        self.enterContext(
            patch.multiple(
                settings,
                admin_emails="Owner@example.com,second@example.com",
                instance_role="main",
                allow_register=False,
            )
        )
        self.enterContext(patch("app.api.auth.register_limiter")).is_allowed.return_value = (
            True,
            0,
        )
        self.owner = UserCreate(email="OWNER@example.com", name="Owner", password="ExamplePass123")
        self.other = self.owner.model_copy(update={"email": "visitor@example.com"})

    async def _bootstrap(self, data: UserCreate) -> None:
        async with self.db.sessions.begin() as session:
            await create_first_admin(session, data)

    async def _register(self, data: UserCreate) -> None:
        async with self.db.sessions.begin() as session:
            await register_account(session, data, "192.0.2.1")

    async def test_only_one_local_bootstrap_even_with_two_eligible_addresses(self) -> None:
        with self.assertRaises(BootstrapError):
            await self._bootstrap(self.other)
        second = self.owner.model_copy(update={"email": "second@example.com"})
        results = await asyncio.gather(
            self._bootstrap(self.owner), self._bootstrap(second), return_exceptions=True
        )
        self.assertEqual(results.count(None), 1)
        self.assertEqual(sum(isinstance(r, BootstrapError) for r in results), 1)
        async with self.db.sessions() as session:
            user = (await session.execute(select(User))).scalar_one()
            self.assertTrue(verify_password(self.owner.password, user.hashed_password))
        with self.assertRaises(HTTPException) as error:
            await self._register(self.other)
        self.assertEqual(error.exception.status_code, 403)

    async def test_signup_never_sends_session_cookies_before_commit(self) -> None:
        await self._bootstrap(self.owner)
        app = FastAPI()
        app.include_router(router)
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        with (
            patch.object(settings, "allow_register", True),
            patch("app.db.session.async_session_maker", self.db.sessions),
            patch.object(
                AsyncSession, "commit", side_effect=RuntimeError("commit failed")
            ) as commit,
        ):
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post("/register", json=self.other.model_dump(mode="json"))
        commit.assert_awaited_once()
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("set-cookie", response.headers)

    async def test_public_signup_cannot_claim_or_block_bootstrap(self) -> None:
        with patch.object(settings, "allow_register", True):
            for visitor in (self.owner, self.other):
                with self.assertRaises(HTTPException) as error:
                    await self._register(visitor)
                self.assertEqual(error.exception.status_code, 403)
            await self._bootstrap(self.owner)
            await self._register(self.other)
            with self.assertRaises(HTTPException) as error:
                await self._register(self.owner.model_copy(update={"email": "SECOND@example.com"}))
            self.assertEqual(error.exception.status_code, 403)
            with self.assertRaises(BootstrapError):
                await self._bootstrap(self.owner)


class ContainerStartupTests(IsolatedAsyncioTestCase):
    async def test_concurrent_migrations_and_missing_keys(self) -> None:
        database = await create_isolated_database(self, create_tables=False)
        self.addAsyncCleanup(database.drop)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / ".heym-secrets"
        env = dict(
            os.environ,
            DATABASE_URL=database.engine.url.render_as_string(hide_password=False),
            SECRET_KEY="",
            ENCRYPTION_KEY="",
            HEYM_AUTO_GENERATE_KEYS="true",
            HEYM_MCP_STDIO_SANDBOX="auto",
            HEYM_PLAYWRIGHT_SANDBOX="auto",
            HEYM_PYTHON_TOOL_SANDBOX="auto",
            HEYM_ACCEPT_CURRENT_ENCRYPTION_KEY="false",
            HEYM_INSTANCE_ROLE="main",
        )
        script = (
            "from app import deployment as d; import sys; "
            "d.KEY_FILE=d.Path(sys.argv[1]); sys.exit(d.main())"
        )

        async def start(**extra: str) -> tuple[int | None, str]:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                script,
                str(path),
                cwd=Path(__file__).resolve().parents[1],
                env={**env, **extra},
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(), timeout=120)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            return process.returncode, output.decode()

        first, second = await asyncio.gather(start(), start())
        values = read_keys(path)
        self.assertEqual(set(values), set(KEYS))
        for status, output in (first, second):
            self.assertEqual(status, 0, output[-400:])
            for value in values.values():
                self.assertNotIn(value, output)
        status, output = await start(ENCRYPTION_KEY="wrong-key-for-test")
        self.assertNotEqual(status, 0)
        self.assertNotIn("wrong-key-for-test", output)
        self.assertNotIn("Running upgrade", output)
        self.assertEqual(read_keys(path), values)
        path.unlink()
        status, output = await start()
        self.assertNotEqual(status, 0)
        self.assertIn("Restore the original", output)
        self.assertFalse(path.exists())


class LocalScriptsTests(TestCase):
    def _run(self, root: Path) -> int:
        import subprocess

        script = Path(__file__).resolve().parents[2] / "scripts/prepare_env.py"
        (root / "scripts").mkdir(exist_ok=True)
        (root / "scripts/prepare_env.py").write_bytes(script.read_bytes())
        return subprocess.run(
            [sys.executable, "scripts/prepare_env.py"],
            cwd=root,
            env={"PATH": str(root)},
            capture_output=True,
        ).returncode

    def test_local_scripts_do_not_replace_missing_keys_for_existing_data(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(directory)
        template = "SECRET_KEY=\nENCRYPTION_KEY=\nDATABASE_URL=\n"
        (root / ".env.example").write_text(template)
        docker = root / "docker"
        docker.write_text("#!/bin/sh\necho heym-postgres-data\n")
        docker.chmod(0o700)
        self.assertNotEqual(self._run(root), 0)
        self.assertFalse((root / ".env").exists())
        docker.write_text("#!/bin/sh\nexit 0\n")
        self.assertEqual(self._run(root), 0)
        config = root / ".env"
        original = config.read_text()
        self.assertNotIn("ENCRYPTION_KEY=\n", original)
        self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o600)
        self.assertEqual(self._run(root), 0)
        self.assertEqual(config.read_text(), original)
        config.write_text(template + "POSTGRES_HOST=db.example.com\n")
        self.assertNotEqual(self._run(root), 0)
        self.assertIn("ENCRYPTION_KEY=\n", config.read_text())
