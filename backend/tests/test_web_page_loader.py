"""``web_page_loader``: URL normalization, the fixed reader script and its outcomes."""

import ast
import json
import unittest
from unittest.mock import patch

from app.services import playwright_sandbox, web_page_loader
from app.services.playwright_code_generator import STEALTH_INIT_SCRIPT
from app.services.web_page_loader import (
    WebPageBlockedError,
    WebPageError,
    audit_target,
    load_page,
    normalize_page_url,
    page_script,
    page_stem,
)


class NormalizeTests(unittest.TestCase):
    def test_scheme_is_added_when_missing(self) -> None:
        self.assertEqual(normalize_page_url(" example.com/haber "), "https://example.com/haber")
        self.assertEqual(normalize_page_url("//example.com"), "https://example.com")
        self.assertEqual(normalize_page_url("http://example.com"), "http://example.com")

    def test_other_schemes_are_refused(self) -> None:
        for url in ("file:///etc/passwd", "ftp://example.com/a", "chrome://settings"):
            with self.subTest(url=url), self.assertRaises(WebPageBlockedError):
                normalize_page_url(url)

    def test_empty_url_is_an_error(self) -> None:
        with self.assertRaises(WebPageError):
            normalize_page_url("  ")

    def test_audit_target_drops_query_and_credentials(self) -> None:
        self.assertEqual(
            audit_target("https://user:pw@example.com:8443/a/b?token=secret#x"),
            "example.com:8443/a/b",
        )

    def test_page_stem_is_a_plain_name(self) -> None:
        stem = page_stem("https://Haber.Example.com/a")
        self.assertRegex(stem, r"^haber\.example\.com-[0-9a-f]{8}$")


class ScriptTests(unittest.TestCase):
    def test_the_url_is_data_inside_one_string_literal(self) -> None:
        url = "https://example.com/?q=\"');import os;os.system('id')#\n__import__('os')"
        script = page_script(url)
        tree = ast.parse(script)
        last = tree.body[-1]
        self.assertIsInstance(last, ast.Expr)
        call = last.value
        self.assertEqual(call.func.id, "_main")
        literal = call.args[0].args[0]
        self.assertIsInstance(literal, ast.Constant)
        self.assertEqual(json.loads(literal.value)["url"], url)
        carriers = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "os.system('id')" in node.value
        ]
        self.assertEqual(carriers, [literal])

    def test_the_script_compiles(self) -> None:
        compile(page_script("https://example.com"), "reader.py", "exec")

    def test_the_browser_runs_with_every_reduce_automation_flags_evasion(self) -> None:
        script = page_script("https://example.com")
        tree = ast.parse(script)
        main = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_main"
        )
        body = ast.unparse(main)

        self.assertIn("_stealth_chromium_launch_kwargs(True)", body)
        self.assertIn("user_agent=_stealth_user_agent(browser)", body)
        self.assertIn("locale='en-US'", body)
        self.assertIn("viewport={'width': 1280, 'height': 720}", body)
        self.assertIn("context.add_init_script(STEALTH_INIT_SCRIPT)", body)
        self.assertIn("_apply_stealth_user_agent_override(page, browser)", body)
        self.assertLess(
            body.index("add_init_script"),
            body.index("context.new_page()"),
            "the init script must be registered before the page exists",
        )
        defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)} | {
            target.id
            for node in tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        self.assertTrue(
            {
                "STEALTH_INIT_SCRIPT",
                "_stealth_user_agent",
                "_stealth_chromium_launch_kwargs",
                "_apply_stealth_user_agent_override",
            }
            <= defined
        )

    def test_the_embedded_init_script_is_the_one_the_node_uses(self) -> None:
        tree = ast.parse(page_script("https://example.com"))
        embedded = next(
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "STEALTH_INIT_SCRIPT"
        )
        self.assertEqual(embedded, STEALTH_INIT_SCRIPT)
        self.assertIn("webdriver", embedded)


class LoadPageTests(unittest.TestCase):
    def _load(self, returncode: int, stdout: str) -> object:
        with patch.object(web_page_loader, "_run", return_value=(returncode, stdout, "err")):
            return load_page("https://example.com")

    def test_page_text(self) -> None:
        page = self._load(
            0,
            json.dumps(
                {
                    "ok": True,
                    "status": 200,
                    "final_url": "https://example.com/",
                    "title": " Örnek ",
                    "total_chars": 5,
                    "text": "metin",
                }
            ),
        )
        self.assertEqual(
            (page.title, page.text, page.final_url), ("Örnek", "metin", "https://example.com/")
        )

    def test_a_file_link_asks_for_an_attachment(self) -> None:
        with self.assertRaisesRegex(WebPageError, "attach"):
            self._load(
                0, json.dumps({"ok": False, "kind": "file", "content_type": "application/pdf"})
            )

    def test_navigation_errors_are_plain_language(self) -> None:
        error = "net::ERR_NAME_NOT_RESOLVED at https://nope.invalid/"
        with self.assertRaisesRegex(WebPageError, "could not be found"):
            self._load(0, json.dumps({"ok": False, "kind": "navigation", "error": error}))

    def test_a_crashed_browser_is_an_error(self) -> None:
        with self.assertRaisesRegex(WebPageError, "could not open"):
            self._load(1, "")

    def test_timeout_and_missing_sandbox(self) -> None:
        with patch.object(web_page_loader, "_run", side_effect=TimeoutError):
            with self.assertRaisesRegex(WebPageError, "45 seconds"):
                load_page("https://example.com")
        unavailable = playwright_sandbox.PlaywrightSandboxUnavailableError("set HEYM_X")
        with patch.object(web_page_loader, "_run", side_effect=unavailable):
            with self.assertRaises(WebPageError) as caught:
                load_page("https://example.com")
        self.assertNotIn("HEYM_X", str(caught.exception))


class RunnerChoiceTests(unittest.TestCase):
    def test_sandbox_by_default(self) -> None:
        with (
            patch.object(playwright_sandbox, "sandbox_mode", return_value="auto"),
            patch.object(playwright_sandbox, "run_script", return_value=(0, "{}", "")) as run,
            patch.object(web_page_loader, "_run_subprocess") as child,
        ):
            web_page_loader._run("script")
        run.assert_called_once_with("script", web_page_loader.RUN_TIMEOUT_SECONDS)
        child.assert_not_called()

    def test_subprocess_when_the_operator_chose_it(self) -> None:
        with (
            patch.object(playwright_sandbox, "sandbox_mode", return_value="subprocess"),
            patch.object(playwright_sandbox, "run_script") as run,
            patch.object(web_page_loader, "_run_subprocess", return_value=(0, "{}", "")) as child,
        ):
            web_page_loader._run("script")
        child.assert_called_once_with("script")
        run.assert_not_called()

    def test_the_child_process_gets_no_backend_secrets(self) -> None:
        captured = {}

        class _Process:
            pid = 1
            returncode = 0

            def __init__(self, *_args: object, **kwargs: object) -> None:
                captured.update(kwargs)

            def communicate(self, *_args: object, **_kwargs: object) -> tuple[str, str]:
                return "{}", ""

        with (
            patch.dict("os.environ", {"SECRET_KEY": "s3cr3t", "PATH": "/bin"}, clear=True),
            patch.object(web_page_loader.subprocess, "Popen", _Process),
        ):
            web_page_loader._run_subprocess("script")
        self.assertNotIn("SECRET_KEY", captured["env"])
        self.assertEqual(captured["env"]["PATH"], "/bin")


if __name__ == "__main__":
    unittest.main()
