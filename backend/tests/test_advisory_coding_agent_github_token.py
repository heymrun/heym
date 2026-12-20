"""The GitHub token must never reach the clone a sandboxed coding agent can read.

The Codex and OpenCode runners cloned and pushed with the token embedded in the URL, so git wrote
it into ``.git/config`` as the origin URL, inside the directory the agent's sandbox mounts
(GHSA-ccv5-pm5h-v86p). They now hand the token to git through a credential helper that lives only
in that one process's environment.
"""

import base64
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from app.services.codex_runner_service import (
    CodexResumeRequest,
    CodexRunnerService,
    CodexRunRequest,
    CodexRunResult,
)
from app.services.opencode_runner_service import (
    OpenCodeRunnerService,
    OpenCodeRunRequest,
    OpenCodeRunResult,
)

TOKEN = "ghp_heymTestToken0123456789"
_HTTP_BACKEND = Path(
    subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip(),
    "git-http-backend",
)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


class _GitHttpServer:
    """Smart-HTTP git over ``git http-backend``; with a token it answers 401 until it gets it."""

    def __init__(self, project_root: Path, token: str | None) -> None:
        self.authorization_headers: list[str] = []
        expected = (
            "Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
            if token
            else None
        )
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                return

            def _serve(self) -> None:
                authorization = self.headers.get("Authorization")
                if authorization:
                    server.authorization_headers.append(authorization)
                if expected is not None and authorization != expected:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                path, _, query = self.path.partition("?")
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                env = {
                    "PATH": os.environ.get("PATH", ""),
                    "GIT_PROJECT_ROOT": str(project_root),
                    "GIT_HTTP_EXPORT_ALL": "1",
                    "REMOTE_USER": "x-access-token",
                    "REMOTE_ADDR": "127.0.0.1",
                    "PATH_INFO": path,
                    "QUERY_STRING": query,
                    "REQUEST_METHOD": self.command,
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    "CONTENT_LENGTH": str(len(body)),
                    "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                    "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
                }
                output = subprocess.run(
                    [str(_HTTP_BACKEND)], input=body, env=env, capture_output=True, check=False
                ).stdout
                separator = b"\r\n\r\n" if b"\r\n\r\n" in output else b"\n\n"
                head, _, payload = output.partition(separator)
                status = 200
                headers: list[tuple[str, str]] = []
                for line in head.decode().splitlines():
                    name, _, value = line.partition(":")
                    if name.lower() == "status":
                        status = int(value.split()[0])
                    elif name:
                        headers.append((name, value.strip()))
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:  # noqa: N802
                self._serve()

            def do_POST(self) -> None:  # noqa: N802
                self._serve()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@unittest.skipUnless(_HTTP_BACKEND.exists(), "git http-backend is not installed")
class GitHubTokenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        source = self.tmp / "source"
        source.mkdir()
        _git(source, "init", "-q", "-b", "main")
        (source / "README.md").write_text("demo\n")
        _git(source, "add", ".")
        _git(source, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "i")
        self.served = self.tmp / "served"
        _git(self.tmp, "clone", "-q", "--bare", str(source), str(self.served / "repo.git"))
        self.server = _GitHttpServer(self.served, TOKEN)
        self.addCleanup(self.server.close)
        self.repo_url = f"{self.server.url}/repo.git"
        self.root = self.tmp / "workspaces"
        self.root.mkdir()

    def _cases(self, url: str, token: str | None) -> list[tuple[object, object, object]]:
        github = {"api_key": token} if token else {}
        opencode = OpenCodeRunRequest(
            repository_url=url,
            base_branch="main",
            task_prompt="t",
            branch_name="heym/run",
            publish_mode="commit_push",
            timeout_seconds=60,
            api_key="k",
            base_url="",
            github_config=github,
        )
        codex = CodexRunRequest(
            repository_url=url,
            base_branch="main",
            task_prompt="t",
            branch_name="heym/run",
            publish_mode="commit_push",
            timeout_seconds=60,
            codex_access_token="",
            github_config=github,
        )
        return [
            (
                OpenCodeRunnerService(cli_command="opencode", workspace_root=str(self.root)),
                opencode,
                OpenCodeRunResult(),
            ),
            (
                CodexRunnerService(cli_command="codex", workspace_root=str(self.root)),
                codex,
                CodexRunResult(status="completed"),
            ),
        ]

    def test_clone_and_push_authenticate_without_writing_the_token_to_the_clone(self) -> None:
        for runner, request, result in self._cases(self.repo_url, TOKEN):
            name = type(runner).__name__
            with self.subTest(name):
                workspace = self.root / name
                branch = f"heym/{name}"
                runner._clone_branch(workspace, request, "main")
                for text in ("first", "second"):
                    (workspace / "notes.txt").write_text(text)
                    runner._commit_changes(workspace, branch, result, new_branch=text == "first")
                    runner._push_branch(workspace, request, branch)
                self.assertNotIn(TOKEN, (workspace / ".git" / "config").read_text())
                self.assertEqual(
                    _git(workspace, "remote", "get-url", "origin").strip(), self.repo_url
                )
                served = _git(self.served / "repo.git", "show", f"{branch}:notes.txt")
                self.assertEqual(served, "second")

    def test_server_refuses_a_clone_without_the_token(self) -> None:
        for runner, request, _result in self._cases(self.repo_url, None):
            with self.subTest(type(runner).__name__), self.assertRaises(ValueError):
                runner._clone_branch(self.root / type(runner).__name__, request, "main")

    def test_operator_credential_helpers_do_not_answer_first(self) -> None:
        operator_config = self.tmp / "gitconfig"
        operator_config.write_text(
            '[credential]\n\thelper = "!f() { echo username=x-access-token; echo password=wrong; }; f"\n'
        )
        with patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(operator_config)}):
            for runner, request, _result in self._cases(self.repo_url, TOKEN):
                with self.subTest(type(runner).__name__):
                    runner._clone_branch(self.root / type(runner).__name__, request, "main")

    def test_token_is_only_sent_when_the_server_asks_for_it(self) -> None:
        public = _GitHttpServer(self.served, None)
        self.addCleanup(public.close)
        for runner, request, _result in self._cases(f"{public.url}/repo.git", "expired-token"):
            with self.subTest(type(runner).__name__):
                runner._clone_branch(self.root / type(runner).__name__, request, "main")
        self.assertEqual(public.authorization_headers, [])

    def test_codex_resume_drops_a_token_left_by_an_older_clone(self) -> None:
        workspace = self.root / "legacy"
        token_url = self.repo_url.replace("http://", f"http://x-access-token:{TOKEN}@")
        _git(self.root, "clone", "-q", token_url, str(workspace))
        self.assertIn(TOKEN, (workspace / ".git" / "config").read_text())
        runner = CodexRunnerService(cli_command="codex", workspace_root=str(self.root))
        request = CodexResumeRequest(
            answer_text="yes",
            thread_id="t",
            workspace_path=str(workspace),
            branch_name="heym/run",
            publish_mode="diff_only",
            base_branch="main",
            repository_url=self.repo_url,
            codex_access_token="",
            github_config={"api_key": TOKEN},
            timeout_seconds=60,
        )
        with (
            patch.object(runner, "_authenticate", side_effect=RuntimeError("agent starts here")),
            self.assertRaises(RuntimeError),
        ):
            runner.resume_task(request)
        self.assertNotIn(TOKEN, (workspace / ".git" / "config").read_text())
        self.assertEqual(_git(workspace, "remote", "get-url", "origin").strip(), self.repo_url)


if __name__ == "__main__":
    unittest.main()
