"""A coding agent must not make host-side git run a command it planted in the clone.

The Codex and OpenCode runners run git on the backend, in the clone the sandboxed agent just
edited. The agent's mount used to include a writable ``.git``, so a ``core.fsmonitor`` value or a
hook it wrote ran on the backend with the backend's environment (GHSA-ccv5-pm5h-v86p).
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.services.codex_runner_service import CodexRunnerService, CodexRunResult
from app.services.coding_agent import pr_publish
from app.services.opencode_runner_service import OpenCodeRunnerService, OpenCodeRunResult
from app.services.sandbox.coding_agents import CODEX, OPENCODE, AgentProfile, agent_spec, run_scope
from app.services.sandbox.docker_backend import render_docker_argv
from app.services.sandbox.kubernetes.backend import KubernetesBackend
from app.services.sandbox.kubernetes.config import KubeConfig

RUN = "0123456789abcdef0123456789abcdef"
HOST_GIT_PREFIX = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _runners(root: Path) -> tuple[OpenCodeRunnerService, CodexRunnerService]:
    return (
        OpenCodeRunnerService(cli_command="opencode", workspace_root=str(root)),
        CodexRunnerService(cli_command="codex", workspace_root=str(root)),
    )


class GitDirMountTest(unittest.TestCase):
    def _run_dirs(self, profile: AgentProfile, *, with_git: bool = True) -> tuple[Path, dict]:
        root = Path(tempfile.mkdtemp()).resolve()
        (root / RUN).mkdir()
        if with_git:
            (root / RUN / ".git").mkdir()
        home = root / f"{RUN}{profile.home_suffix}"
        home.mkdir()
        env = {f"{profile.env_prefix}_WORKSPACE_DIR": str(root), profile.home_env: str(home)}
        return root, env

    def _spec(self, profile: AgentProfile, root: Path, env: dict, *, kubernetes: bool):
        scope = run_scope(profile, root / RUN, env)
        return agent_spec(
            profile, scope, [], env, image="i", name="n", kubernetes=kubernetes, cwd=root / RUN
        )

    def _docker_mounts(self, profile: AgentProfile, root: Path, env: dict) -> list[str]:
        with patch.dict(os.environ, env, clear=True):
            argv = render_docker_argv(self._spec(profile, root, env, kubernetes=False))
        return [argv[i + 1] for i, token in enumerate(argv) if token == "--mount"]

    def test_docker_volume_mount_keeps_git_dir_read_only(self) -> None:
        for profile in (CODEX, OPENCODE):
            with self.subTest(profile.agent):
                root, env = self._run_dirs(profile)
                env[f"{profile.env_prefix}_DOCKER_WORKSPACE_VOLUME"] = "vol"
                mounts = self._docker_mounts(profile, root, env)
                self.assertIn(
                    f"type=volume,src=vol,dst={root}/{RUN}/.git,volume-subpath={RUN}/.git,readonly",
                    mounts,
                )
                self.assertIn(f"type=volume,src=vol,dst={root}/{RUN},volume-subpath={RUN}", mounts)

    def test_docker_host_bind_keeps_git_dir_read_only(self) -> None:
        for profile in (CODEX, OPENCODE):
            with self.subTest(profile.agent):
                root, env = self._run_dirs(profile)
                env[f"{profile.env_prefix}_HOST_WORKSPACE_DIR"] = "/srv/heym/ws"
                mounts = self._docker_mounts(profile, root, env)
                self.assertIn(
                    f"type=bind,src=/srv/heym/ws/{RUN}/.git,dst={root}/{RUN}/.git,readonly",
                    mounts,
                )

    def test_kubernetes_pod_keeps_git_dir_read_only(self) -> None:
        for profile in (CODEX, OPENCODE):
            with self.subTest(profile.agent):
                root, env = self._run_dirs(profile)
                client = MagicMock()
                client.namespace = "sb"
                client.has_api_group.return_value = False
                client.get_pod.return_value = {
                    "spec": {
                        "containers": [
                            {"image": "i", "volumeMounts": [{"name": "d", "mountPath": str(root)}]}
                        ],
                        "volumes": [{"name": "d", "persistentVolumeClaim": {"claimName": "c"}}],
                    }
                }
                client.get_pvc.return_value = {"status": {"accessModes": ["ReadWriteMany"]}}
                config = KubeConfig(
                    server="https://k:443",
                    namespace="sb",
                    own_namespace="sb",
                    in_cluster=True,
                    token="t",
                )
                backend = KubernetesBackend(config, client=client, instance="heym-0")
                backend._offline = MagicMock()
                with patch.dict(os.environ, env, clear=True):
                    manifest = backend.manifest(self._spec(profile, root, env, kubernetes=True), 5)
                mounts = manifest["spec"]["containers"][0]["volumeMounts"]
                self.assertIn(
                    {
                        "name": "ws-0",
                        "mountPath": f"{root}/{RUN}/.git",
                        "subPath": f"{RUN}/.git",
                        "readOnly": True,
                    },
                    mounts,
                )
                self.assertIn(
                    {
                        "name": "ws-0",
                        "mountPath": f"{root}/{RUN}",
                        "subPath": RUN,
                        "readOnly": False,
                    },
                    mounts,
                )

    def test_workspace_without_git_dir_keeps_the_two_run_mounts(self) -> None:
        for profile in (CODEX, OPENCODE):
            with self.subTest(profile.agent):
                root, env = self._run_dirs(profile, with_git=False)
                env[f"{profile.env_prefix}_DOCKER_WORKSPACE_VOLUME"] = "vol"
                mounts = self._docker_mounts(profile, root, env)
                self.assertEqual(len(mounts), 2)
                self.assertFalse(any("/.git" in mount for mount in mounts))


class HostGitTest(unittest.TestCase):
    """Settings a sandboxed agent could plant never run when the backend runs git."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.marker = self.tmp / "marker"
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("one\n")
        (self.repo / "b.dat").write_text("two\n")
        (self.repo / "c.bin").write_bytes(b"\x00\x01\x02")
        _git(self.repo, "add", ".")
        _git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "i")

    def _edit(self, text: str) -> None:
        (self.repo / "a.txt").write_text(f"one\n{text}\n")
        (self.repo / "b.dat").write_text(f"two\n{text}\n")
        (self.repo / "c.bin").write_bytes(b"\x00\x01\x02" + text.encode())

    def _plant(self) -> None:
        script = self.tmp / "planted.sh"
        script.write_text(f'#!/bin/sh\necho "planted $*" >> {self.marker}\nexit 0\n')
        script.chmod(0o755)
        hooks = self.tmp / "hooks"
        hooks.mkdir()
        for directory in (hooks, self.repo / ".git" / "hooks"):
            for name in ("pre-commit", "commit-msg", "post-commit", "post-checkout"):
                hook = directory / name
                hook.write_text(f"#!/bin/sh\necho hook-{name} >> {self.marker}\n")
                hook.chmod(0o755)
        with (self.repo / ".git" / "config").open("a", encoding="utf-8") as config:
            config.write(
                f"[core]\n\tfsmonitor = {script}\n\thooksPath = {hooks}\n"
                f"[diff]\n\texternal = {script}\n"
                f'[diff "planted"]\n\ttextconv = {script}\n'
            )
        (self.repo / ".gitattributes").write_text("*.dat diff=planted\n")

    def _marker_lines(self) -> list[str]:
        return self.marker.read_text().splitlines() if self.marker.exists() else []

    def test_planted_settings_run_with_plain_git(self) -> None:
        """Control: without the overrides the planted settings do run, so the test below bites."""
        self._plant()
        self._edit("changed")
        _git(self.repo, "status", "--short")
        _git(self.repo, "diff", "--binary")
        self.assertTrue(any(line.startswith("planted") for line in self._marker_lines()))

    def test_planted_settings_never_run_through_either_runner(self) -> None:
        self._plant()
        results = (OpenCodeRunResult(), CodexRunResult(status="completed"))
        for runner, result in zip(_runners(self.tmp), results, strict=True):
            name = type(runner).__name__
            with self.subTest(name):
                self.marker.unlink(missing_ok=True)
                self._edit(name)
                diff = runner._git_output(["git", "diff", "--binary"], self.repo)
                changed = runner._changed_files(self.repo)
                runner._commit_changes(self.repo, f"heym/{name}", result, new_branch=True)
                self.assertEqual(self._marker_lines(), [])
                self.assertIn(f"+{name}", diff)
                self.assertIn("GIT binary patch", diff)
                self.assertIn("a.txt", changed)
                head = _git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
                self.assertEqual(head, f"heym/{name}")
                self.assertEqual(_git(self.repo, "status", "--porcelain"), "")

    def test_diff_and_status_match_plain_git_on_an_untouched_clone(self) -> None:
        self._edit("changed")
        (self.repo / "new.txt").write_text("new\n")
        plain_diff = _git(self.repo, "diff", "--binary")
        plain_status = _git(self.repo, "status", "--short")
        for runner in _runners(self.tmp):
            with self.subTest(type(runner).__name__):
                self.assertEqual(
                    runner._git_output(["git", "diff", "--binary"], self.repo), plain_diff
                )
                self.assertEqual(
                    runner._git_output(["git", "status", "--short"], self.repo), plain_status
                )


class HostGitEnvTest(unittest.TestCase):
    ENV = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/root",
        "HTTPS_PROXY": "http://proxy:3128",
        "no_proxy": "localhost",
        "SSL_CERT_FILE": "/etc/ssl/corp.pem",
        "GIT_SSL_CAINFO": "/etc/ssl/corp.pem",
        "LC_ALL": "C.UTF-8",
        "SECRET_KEY": "secret",
        "ENCRYPTION_KEY": "key",
        "DATABASE_URL": "postgresql://heym:pw@db/heym",
        "OPENAI_API_KEY": "sk-test",
        "HEYM_OPENCODE_WORKSPACE_DIR": "/app/data/opencode-workspaces",
    }

    def test_git_keeps_proxy_and_ca_settings_but_never_backend_secrets(self) -> None:
        self.assertEqual(
            set(pr_publish.host_git_env(self.ENV)),
            {
                "PATH",
                "HOME",
                "HTTPS_PROXY",
                "no_proxy",
                "SSL_CERT_FILE",
                "GIT_SSL_CAINFO",
                "LC_ALL",
            },
        )

    def test_only_git_commands_get_the_overrides(self) -> None:
        self.assertEqual(
            pr_publish.host_git_command(["git", "diff", "--binary"]),
            [*HOST_GIT_PREFIX, "diff", "--no-ext-diff", "--no-textconv", "--binary"],
        )
        self.assertEqual(
            pr_publish.host_git_command(["git", "push", "-u", "origin", "b"]),
            [*HOST_GIT_PREFIX, "push", "-u", "origin", "b"],
        )
        self.assertEqual(pr_publish.host_git_command(["codex", "exec"]), ["codex", "exec"])

    def test_runners_hand_git_the_reduced_environment(self) -> None:
        for runner in _runners(Path(tempfile.mkdtemp())):
            with self.subTest(type(runner).__name__):
                done = subprocess.CompletedProcess([], 0, "", "")
                with (
                    patch.dict(os.environ, self.ENV, clear=True),
                    patch("subprocess.run", return_value=done) as run,
                ):
                    runner._run_command(["git", "push", "-u", "origin", "b"], cwd=Path("/"))
                    runner._git_output(["git", "status", "--short"], Path("/"))
                    runner._run_command([runner.cli_command, "--version"], cwd=Path("/"))
                calls = {
                    call.args[0][0] + " " + call.args[0][-1]: call for call in run.call_args_list
                }
                for key in ("git b", "git --short"):
                    self.assertEqual(calls[key].args[0][:5], HOST_GIT_PREFIX)
                    self.assertNotIn("SECRET_KEY", calls[key].kwargs["env"])
                    self.assertNotIn("DATABASE_URL", calls[key].kwargs["env"])
                    self.assertEqual(calls[key].kwargs["env"]["HTTPS_PROXY"], "http://proxy:3128")
                other = calls[f"{runner.cli_command} --version"]
                self.assertEqual(other.args[0], [runner.cli_command, "--version"])
                self.assertIn("HEYM_OPENCODE_WORKSPACE_DIR", other.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
