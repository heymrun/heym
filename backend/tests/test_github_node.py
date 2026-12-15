"""Unit tests for GitHubService and the workflow executor GitHub branch."""

import base64
import socket
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx

from app.db.models import CredentialType
from app.services.github_service import GitHubService

# A public api.github.com address. The tests below never connect to it; the SSRF guard only
# needs a globally routable answer so it lets the credential base URL through.
_GITHUB_PUBLIC_ADDRESS = "140.82.112.6"
_GITHUB_HOSTS = frozenset({"api.github.com", "uploads.github.com"})
_REAL_GETADDRINFO = socket.getaddrinfo


def _github_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> list[Any]:
    """Answer GitHub hosts with a fixed public address; resolve anything else normally."""
    name = host.decode() if isinstance(host, bytes) else str(host or "")
    if name.lower().rstrip(".") in _GITHUB_HOSTS:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (_GITHUB_PUBLIC_ADDRESS, 0))]
    return _REAL_GETADDRINFO(host, *args, **kwargs)


class _PinnedGitHubDnsTestCase(unittest.TestCase):
    """Keep tests that build a real ``GitHubService`` off live DNS.

    ``GitHubService()`` runs the SSRF guard on its base and uploads URLs, and the guard
    resolves both hosts. Some CI runners answer ``api.github.com`` with an address the
    guard refuses, which failed every test here at random. The guard still runs; only
    the lookup is pinned.
    """

    def setUp(self) -> None:
        super().setUp()
        dns = patch("app.services.ssrf_guard.socket.getaddrinfo", side_effect=_github_getaddrinfo)
        dns.start()
        self.addCleanup(dns.stop)


def _make_config() -> dict[str, str]:
    return {
        "api_key": "ghp_test_token",
        "base_url": "https://api.github.com",
    }


def _make_response(status_code: int, payload: object) -> httpx.Response:
    request = httpx.Request("GET", "https://api.github.com/test")
    return httpx.Response(status_code=status_code, json=payload, request=request)


class GitHubServiceTests(unittest.TestCase):
    def test_get_repository_returns_json(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(200, {"full_name": "octo/repo"})

        service = GitHubService(_make_config(), client=client)
        result = service.get_repository("octo", "repo")

        self.assertEqual(result["full_name"], "octo/repo")
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ghp_test_token")

    def test_repository_metadata_actions_use_expected_endpoints(self) -> None:
        encoded = base64.b64encode(b"MIT License").decode("ascii")
        client = MagicMock()
        client.request.side_effect = [
            _make_response(
                200,
                {
                    "license": {"name": "MIT License", "spdx_id": "MIT"},
                    "encoding": "base64",
                    "content": encoded,
                },
            ),
            _make_response(200, {"health_percentage": 95}),
            _make_response(200, [{"path": "/README.md", "count": 20}]),
            _make_response(200, [{"referrer": "google.com", "count": 10}]),
        ]
        service = GitHubService(_make_config(), client=client)

        license_data = service.get_repository_license("octo", "repo")
        profile = service.get_repository_profile("octo", "repo")
        paths = service.list_popular_paths("octo", "repo")
        referrers = service.list_referrers("octo", "repo")

        self.assertEqual(license_data["decoded_content"], "MIT License")
        self.assertEqual(profile["health_percentage"], 95)
        self.assertEqual(paths[0]["path"], "/README.md")
        self.assertEqual(referrers[0]["referrer"], "google.com")
        calls = client.request.call_args_list
        self.assertTrue(calls[0].args[1].endswith("/repos/octo/repo/license"))
        self.assertTrue(calls[1].args[1].endswith("/repos/octo/repo/community/profile"))
        self.assertTrue(calls[2].args[1].endswith("/repos/octo/repo/traffic/popular/paths"))
        self.assertTrue(calls[3].args[1].endswith("/repos/octo/repo/traffic/popular/referrers"))

    def test_create_issue_sends_optional_fields(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(201, {"number": 42, "title": "Bug"})

        service = GitHubService(_make_config(), client=client)
        result = service.create_issue(
            "octo",
            "repo",
            "Bug",
            body="Details",
            labels=["bug"],
            assignees=["monalisa"],
        )

        self.assertEqual(result["number"], 42)
        _, kwargs = client.request.call_args
        self.assertEqual(
            kwargs["json"],
            {
                "title": "Bug",
                "body": "Details",
                "labels": ["bug"],
                "assignees": ["monalisa"],
            },
        )

    def test_list_issues_filters_out_pull_requests(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(
            200,
            [
                {"number": 1, "title": "Issue only"},
                {
                    "number": 2,
                    "title": "Actually a PR",
                    "pull_request": {"url": "https://api.github.com/pulls/2"},
                },
            ],
        )

        service = GitHubService(_make_config(), client=client)
        result = service.list_issues("octo", "repo")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["number"], 1)

    def test_repository_issue_and_pull_request_filters_are_forwarded(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, []),
            _make_response(200, []),
        ]
        service = GitHubService(_make_config(), client=client)

        service.list_issues(
            "octo",
            "repo",
            state="all",
            per_page=250,
            assignee="monalisa",
            creator="octocat",
            mentioned="hubot",
            labels="bug,backend",
            since="2026-01-01T00:00:00Z",
            sort="updated",
            direction="asc",
        )
        service.list_pull_requests(
            "octo",
            "repo",
            state="closed",
            per_page=50,
            sort="popularity",
            direction="desc",
        )

        issue_call, pull_call = client.request.call_args_list
        self.assertEqual(
            issue_call.kwargs["params"],
            {
                "state": "all",
                "per_page": 100,
                "assignee": "monalisa",
                "creator": "octocat",
                "mentioned": "hubot",
                "labels": "bug,backend",
                "since": "2026-01-01T00:00:00Z",
                "sort": "updated",
                "direction": "asc",
            },
        )
        self.assertEqual(
            pull_call.kwargs["params"],
            {
                "state": "closed",
                "per_page": 50,
                "sort": "popularity",
                "direction": "desc",
            },
        )

    def test_update_issue_sends_edit_fields(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(
            200,
            {"number": 42, "title": "Updated", "state": "closed"},
        )

        service = GitHubService(_make_config(), client=client)
        result = service.update_issue(
            "octo",
            "repo",
            42,
            title="Updated",
            body="Done",
            state="closed",
            state_reason="completed",
            labels=[],
            assignees=["monalisa"],
        )

        self.assertEqual(result["state"], "closed")
        method, url = client.request.call_args.args
        self.assertEqual(method, "PATCH")
        self.assertTrue(url.endswith("/repos/octo/repo/issues/42"))
        kwargs = client.request.call_args.kwargs
        self.assertEqual(
            kwargs["json"],
            {
                "title": "Updated",
                "body": "Done",
                "state": "closed",
                "state_reason": "completed",
                "labels": [],
                "assignees": ["monalisa"],
            },
        )

    def test_lock_issue_sends_lock_reason(self) -> None:
        client = MagicMock()
        request = httpx.Request("PUT", "https://api.github.com/test")
        client.request.return_value = httpx.Response(status_code=204, request=request)

        service = GitHubService(_make_config(), client=client)
        result = service.lock_issue("octo", "repo", 42, lock_reason="resolved")

        self.assertEqual(
            result,
            {"issue_number": 42, "locked": True, "lock_reason": "resolved"},
        )
        method, url = client.request.call_args.args
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith("/repos/octo/repo/issues/42/lock"))
        self.assertEqual(client.request.call_args.kwargs["json"], {"lock_reason": "resolved"})

    def test_create_review_sends_event_body_and_commit(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(
            200,
            {"id": 77, "state": "CHANGES_REQUESTED"},
        )

        service = GitHubService(_make_config(), client=client)
        result = service.create_review(
            "octo",
            "repo",
            42,
            "REQUEST_CHANGES",
            body="Please add tests",
            commit_id="abc123",
        )

        self.assertEqual(result["id"], 77)
        method, url = client.request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/repos/octo/repo/pulls/42/reviews"))
        self.assertEqual(
            client.request.call_args.kwargs["json"],
            {
                "event": "REQUEST_CHANGES",
                "body": "Please add tests",
                "commit_id": "abc123",
            },
        )

    def test_get_list_and_update_review_use_review_endpoints(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, {"id": 77}),
            _make_response(200, [{"id": 77}, {"id": 78}]),
            _make_response(200, {"id": 77, "body": "Updated"}),
        ]
        service = GitHubService(_make_config(), client=client)

        review = service.get_review("octo", "repo", 42, 77)
        reviews = service.list_reviews("octo", "repo", 42, per_page=250)
        updated = service.update_review("octo", "repo", 42, 77, "Updated")

        self.assertEqual(review["id"], 77)
        self.assertEqual(len(reviews), 2)
        self.assertEqual(updated["body"], "Updated")
        first_call, second_call, third_call = client.request.call_args_list
        self.assertEqual(first_call.args[0], "GET")
        self.assertTrue(first_call.args[1].endswith("/pulls/42/reviews/77"))
        self.assertEqual(second_call.kwargs["params"], {"per_page": 100})
        self.assertEqual(third_call.args[0], "PUT")
        self.assertEqual(third_call.kwargs["json"], {"body": "Updated"})

    def test_get_file_decodes_base64(self) -> None:
        encoded = base64.b64encode("hello".encode("utf-8")).decode("ascii")
        client = MagicMock()
        client.request.return_value = _make_response(
            200,
            {
                "name": "README.md",
                "path": "README.md",
                "sha": "abc123",
                "encoding": "base64",
                "content": encoded,
                "html_url": "https://github.com/octo/repo/blob/main/README.md",
            },
        )

        service = GitHubService(_make_config(), client=client)
        result = service.get_file("octo", "repo", "README.md")

        self.assertEqual(result["content"], "hello")
        self.assertEqual(result["sha"], "abc123")

    def test_upsert_file_reuses_existing_sha_when_available(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, {"sha": "existing-sha"}),
            _make_response(
                200,
                {
                    "content": {"path": "README.md", "sha": "new-sha"},
                    "commit": {"sha": "commit-sha"},
                },
            ),
        ]

        service = GitHubService(_make_config(), client=client)
        result = service.upsert_file(
            "octo",
            "repo",
            "README.md",
            "Update README",
            "Hello world",
            branch="main",
        )

        self.assertEqual(result["sha"], "new-sha")
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["json"]["sha"], "existing-sha")
        self.assertIn("content", kwargs["json"])

    def test_delete_file_fetches_sha_before_delete(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, {"sha": "existing-sha"}),
            _make_response(200, {"commit": {"sha": "commit-sha"}}),
        ]

        service = GitHubService(_make_config(), client=client)
        result = service.delete_file(
            "octo",
            "repo",
            "README.md",
            "Remove README",
            branch="main",
        )

        self.assertTrue(result["deleted"])
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["json"]["sha"], "existing-sha")
        self.assertEqual(kwargs["json"]["message"], "Remove README")

    def test_create_release_sends_release_payload(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(201, {"id": 7, "tag_name": "v1.2.3"})

        service = GitHubService(_make_config(), client=client)
        result = service.create_release(
            "octo",
            "repo",
            "v1.2.3",
            name="Version 1.2.3",
            body="Release notes",
            target_commitish="main",
            draft=True,
            prerelease=False,
        )

        self.assertEqual(result["id"], 7)
        _, kwargs = client.request.call_args
        self.assertEqual(
            kwargs["json"],
            {
                "tag_name": "v1.2.3",
                "name": "Version 1.2.3",
                "body": "Release notes",
                "target_commitish": "main",
                "draft": True,
                "prerelease": False,
            },
        )

    def test_upload_release_asset_posts_binary_to_upload_host(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(
            201,
            {
                "name": "ui.png",
                "browser_download_url": "https://github.com/octo/repo/releases/download/t/ui.png",
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui.png"
            path.write_bytes(b"png-bytes")
            service = GitHubService(_make_config(), client=client)
            result = service.upload_release_asset(
                "octo",
                "repo",
                99,
                str(path),
                name="ui.png",
                content_type="image/png",
                upload_url="https://uploads.github.com/repos/octo/repo/releases/99/assets{?name,label}",
            )

        self.assertEqual(result["name"], "ui.png")
        args, kwargs = client.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "https://uploads.github.com/repos/octo/repo/releases/99/assets?name=ui.png",
        )
        self.assertEqual(kwargs["content"], b"png-bytes")
        self.assertEqual(kwargs["headers"]["Content-Type"], "image/png")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ghp_test_token")

    def test_get_release_by_tag_uses_tags_endpoint(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(200, {"id": 5, "tag_name": "codex-pr-assets"})
        service = GitHubService(_make_config(), client=client)
        result = service.get_release_by_tag("octo", "repo", "codex-pr-assets")
        self.assertEqual(result["id"], 5)
        args, _kwargs = client.request.call_args
        self.assertEqual(args[0], "GET")
        self.assertTrue(str(args[1]).endswith("/repos/octo/repo/releases/tags/codex-pr-assets"))

    def test_delete_release_asset_uses_assets_endpoint(self) -> None:
        client = MagicMock()
        request = httpx.Request("DELETE", "https://api.github.com/test")
        client.request.return_value = httpx.Response(status_code=204, request=request)
        service = GitHubService(_make_config(), client=client)
        result = service.delete_release_asset("octo", "repo", 55)
        self.assertTrue(result["deleted"])
        args, _kwargs = client.request.call_args
        self.assertEqual(args[0], "DELETE")
        self.assertTrue(str(args[1]).endswith("/repos/octo/repo/releases/assets/55"))

    def test_dispatch_workflow_accepts_no_content_response(self) -> None:
        client = MagicMock()
        request = httpx.Request("POST", "https://api.github.com/test")
        client.request.return_value = httpx.Response(status_code=204, request=request)

        service = GitHubService(_make_config(), client=client)
        result = service.dispatch_workflow(
            "octo",
            "repo",
            "build.yml",
            "main",
            inputs={"environment": "prod"},
        )

        self.assertTrue(result["dispatched"])
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["json"]["ref"], "main")
        self.assertEqual(kwargs["json"]["inputs"], {"environment": "prod"})

    def test_dispatch_workflow_returns_run_details_from_created_response(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(
            200,
            {
                "workflow_run_id": 123,
                "run_url": "https://api.github.com/repos/octo/repo/actions/runs/123",
                "html_url": "https://github.com/octo/repo/actions/runs/123",
            },
        )

        service = GitHubService(_make_config(), client=client)
        result = service.dispatch_workflow("octo", "repo", "build.yml", "main")

        self.assertTrue(result["dispatched"])
        self.assertEqual(result["workflow_run_id"], 123)
        self.assertEqual(result["ref"], "main")

    def test_enable_disable_and_usage_workflow_endpoints(self) -> None:
        client = MagicMock()
        request = httpx.Request("PUT", "https://api.github.com/test")
        client.request.side_effect = [
            httpx.Response(status_code=204, request=request),
            httpx.Response(status_code=204, request=request),
            _make_response(200, {"billable": {"UBUNTU": {"total_ms": 1200}}}),
        ]

        service = GitHubService(_make_config(), client=client)
        enabled = service.enable_workflow("octo", "repo", "build.yml")
        disabled = service.disable_workflow("octo", "repo", "build.yml")
        usage = service.get_workflow_usage("octo", "repo", "build.yml")

        self.assertTrue(enabled["enabled"])
        self.assertTrue(disabled["disabled"])
        self.assertEqual(usage["billable"]["UBUNTU"]["total_ms"], 1200)
        enable_call, disable_call, usage_call = client.request.call_args_list
        self.assertTrue(enable_call.args[1].endswith("/actions/workflows/build.yml/enable"))
        self.assertTrue(disable_call.args[1].endswith("/actions/workflows/build.yml/disable"))
        self.assertTrue(usage_call.args[1].endswith("/actions/workflows/build.yml/timing"))

    def test_dispatch_workflow_and_wait_returns_completed_run(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, {"workflow_run_id": 123}),
            _make_response(
                200,
                {"id": 123, "status": "completed", "conclusion": "success"},
            ),
        ]
        service = GitHubService(_make_config(), client=client)

        result = service.dispatch_workflow_and_wait(
            "octo",
            "repo",
            "build.yml",
            "main",
            timeout_seconds=10,
            poll_interval_seconds=0.1,
        )

        self.assertTrue(result["completed"])
        self.assertEqual(result["conclusion"], "success")
        self.assertEqual(result["workflow_run"]["id"], 123)

    def test_dispatch_workflow_and_wait_discovers_run_after_no_content_response(self) -> None:
        client = MagicMock()
        request = httpx.Request("POST", "https://api.github.com/test")
        client.request.side_effect = [
            httpx.Response(status_code=204, request=request),
            _make_response(
                200,
                {
                    "workflow_runs": [
                        {
                            "id": 456,
                            "event": "workflow_dispatch",
                            "head_branch": "main",
                            "created_at": "2099-01-01T00:00:00Z",
                            "status": "queued",
                        }
                    ]
                },
            ),
            _make_response(
                200,
                {"id": 456, "status": "completed", "conclusion": "success"},
            ),
        ]
        service = GitHubService(_make_config(), client=client)

        result = service.dispatch_workflow_and_wait(
            "octo",
            "repo",
            "build.yml",
            "main",
            timeout_seconds=10,
            poll_interval_seconds=0.1,
        )

        self.assertTrue(result["completed"])
        self.assertEqual(result["workflow_run_id"], 456)
        self.assertEqual(result["workflow_run"]["id"], 456)
        discovery_call = client.request.call_args_list[1]
        self.assertTrue(discovery_call.args[1].endswith("/actions/workflows/build.yml/runs"))
        self.assertEqual(
            discovery_call.kwargs["params"],
            {"event": "workflow_dispatch", "per_page": 100},
        )

    def test_user_actions_use_expected_endpoints(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_response(200, [{"name": "repo"}]),
            _make_response(200, [{"number": 1}]),
            _make_response(201, {"id": 9, "email": "user@example.com"}),
        ]
        service = GitHubService(_make_config(), client=client)

        repositories = service.get_user_repositories("octocat", per_page=50)
        issues = service.get_user_issues(
            state="all",
            per_page=50,
            mentioned="hubot",
            labels="bug",
            sort="updated",
            direction="asc",
        )
        invitation = service.invite_user("octo-org", "user@example.com")

        self.assertEqual(repositories[0]["name"], "repo")
        self.assertEqual(issues[0]["number"], 1)
        self.assertEqual(invitation["id"], 9)
        calls = client.request.call_args_list
        self.assertTrue(calls[0].args[1].endswith("/users/octocat/repos"))
        self.assertTrue(calls[1].args[1].endswith("/issues"))
        self.assertEqual(calls[1].kwargs["params"]["filter"], "mentioned")
        self.assertNotIn("mentioned", calls[1].kwargs["params"])
        self.assertTrue(calls[2].args[1].endswith("/orgs/octo-org/invitations"))

    def test_update_release_includes_false_boolean_fields(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(200, {"id": 7, "tag_name": "v1.2.4"})

        service = GitHubService(_make_config(), client=client)
        result = service.update_release(
            "octo",
            "repo",
            7,
            name="",
            body="",
            draft=False,
            prerelease=False,
        )

        self.assertEqual(result["id"], 7)
        _, kwargs = client.request.call_args
        self.assertEqual(
            kwargs["json"],
            {
                "name": "",
                "body": "",
                "draft": False,
                "prerelease": False,
            },
        )

    def test_request_raises_value_error_on_api_error(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_response(404, {"message": "Not Found"})

        service = GitHubService(_make_config(), client=client)

        with self.assertRaises(ValueError) as ctx:
            service.get_repository("octo", "missing")

        self.assertIn("GitHub API error", str(ctx.exception))


def _make_github_workflow(github_data: dict) -> tuple[list[dict], list[dict], dict]:
    nodes = [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "start", "value": "hello", "inputFields": [{"key": "text"}]},
        },
        {
            "id": "github",
            "type": "github",
            "position": {"x": 200, "y": 0},
            "data": {"label": "githubNode", **github_data},
        },
        {
            "id": "out",
            "type": "output",
            "position": {"x": 400, "y": 0},
            "data": {"label": "out", "message": "$githubNode", "allowDownstream": False},
        },
    ]
    edges = [
        {"id": "e1", "source": "start", "target": "github"},
        {"id": "e2", "source": "github", "target": "out"},
    ]
    return nodes, edges, {"text": "hello"}


class GitHubExecutorBranchTests(_PinnedGitHubDnsTestCase):
    def test_missing_credential_results_in_error(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "",
                "githubOperation": "getRepository",
                "githubOwner": "octo",
                "githubRepo": "repo",
            }
        )
        executor = WorkflowExecutor(nodes=nodes, edges=edges)
        result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(result.status, "error")
        github_result = next(
            (r for r in result.node_results if r["node_label"] == "githubNode"), None
        )
        self.assertIsNotNone(github_result)
        self.assertIn("credential", github_result.get("error", "").lower())

    def test_get_repository_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getRepository",
                "githubOwner": "octo",
                "githubRepo": "repo",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.get_repository",
                    return_value={"full_name": "octo/repo"},
                ) as mock_get_repo:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_get_repo.assert_called_once_with("octo", "repo")
        self.assertEqual(result.status, "success")

    def test_get_repository_profile_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getRepositoryProfile",
                "githubOwner": "octo",
                "githubRepo": "repo",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.get_repository_profile",
                    return_value={"health_percentage": 95},
                ) as mock_profile:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_profile.assert_called_once_with("octo", "repo")
        self.assertEqual(result.status, "success")

    def test_list_issues_operation_forwards_repository_filters(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "listIssues",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubState": "all",
                "githubPerPage": "50",
                "githubAssignee": "monalisa",
                "githubCreator": "octocat",
                "githubMentioned": "hubot",
                "githubLabelsFilter": "bug,backend",
                "githubSince": "2026-01-01T00:00:00Z",
                "githubSort": "updated",
                "githubDirection": "asc",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.list_issues",
                    return_value=[],
                ) as mock_list_issues:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_list_issues.assert_called_once_with(
            "octo",
            "repo",
            state="all",
            per_page=50,
            assignee="monalisa",
            creator="octocat",
            mentioned="hubot",
            labels="bug,backend",
            since="2026-01-01T00:00:00Z",
            sort="updated",
            direction="asc",
        )
        self.assertEqual(result.status, "success")

    def test_create_issue_operation_parses_json_arrays(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "createIssue",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubTitle": "Bug report",
                "githubBody": "$input.text",
                "githubLabels": '["bug", "triage"]',
                "githubAssignees": '["monalisa"]',
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.create_issue",
                    return_value={"number": 9, "title": "Bug report"},
                ) as mock_create_issue:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_create_issue.assert_called_once_with(
            "octo",
            "repo",
            "Bug report",
            body="hello",
            labels=["bug", "triage"],
            assignees=["monalisa"],
        )
        self.assertEqual(result.status, "success")

    def test_invalid_labels_json_results_in_error(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "createIssue",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubTitle": "Bug report",
                "githubLabels": "{bad json",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(result.status, "error")
        github_result = next(
            (r for r in result.node_results if r["node_label"] == "githubNode"), None
        )
        self.assertIsNotNone(github_result)
        self.assertIn("labels", github_result.get("error", "").lower())

    def test_create_comment_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "createComment",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubIssueNumber": "14",
                "githubCommentBody": "$input.text",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.create_issue_comment",
                    return_value={"id": 88, "html_url": "https://github.com/comment"},
                ) as mock_create_comment:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_create_comment.assert_called_once_with("octo", "repo", 14, "hello")
        self.assertEqual(result.status, "success")

    def test_list_organization_repositories_does_not_require_repo(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "listOrganizationRepositories",
                "githubOwner": "octo-org",
                "githubRepo": "",
                "githubPerPage": "50",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.list_organization_repositories",
                    return_value=[{"full_name": "octo-org/repo"}],
                ) as mock_list_repos:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_list_repos.assert_called_once_with("octo-org", per_page=50)
        self.assertEqual(result.status, "success")

    def test_dispatch_workflow_parses_inputs_json(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "dispatchWorkflow",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubWorkflowId": "build.yml",
                "githubBranch": "main",
                "githubWorkflowInputs": '{"environment":"prod"}',
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.dispatch_workflow",
                    return_value={"dispatched": True, "workflow_id": "build.yml"},
                ) as mock_dispatch:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_dispatch.assert_called_once_with(
            "octo",
            "repo",
            "build.yml",
            "main",
            inputs={"environment": "prod"},
        )
        self.assertEqual(result.status, "success")

    def test_enable_workflow_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "enableWorkflow",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubWorkflowId": "build.yml",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.enable_workflow",
                    return_value={"workflow_id": "build.yml", "enabled": True},
                ) as mock_enable:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_enable.assert_called_once_with("octo", "repo", "build.yml")
        self.assertEqual(result.status, "success")

    def test_get_workflow_usage_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getWorkflowUsage",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubWorkflowId": "build.yml",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.get_workflow_usage",
                    return_value={"billable": {"UBUNTU": {"total_ms": 1200}}},
                ) as mock_usage:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_usage.assert_called_once_with("octo", "repo", "build.yml")
        self.assertEqual(result.status, "success")

    def test_dispatch_workflow_and_wait_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "dispatchWorkflowAndWait",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubWorkflowId": "build.yml",
                "githubBranch": "main",
                "githubWorkflowInputs": '{"environment":"prod"}',
                "githubWaitTimeoutSeconds": "120",
                "githubPollIntervalSeconds": "2",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.dispatch_workflow_and_wait",
                    return_value={"completed": True, "conclusion": "success"},
                ) as mock_wait:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_wait.assert_called_once_with(
            "octo",
            "repo",
            "build.yml",
            "main",
            inputs={"environment": "prod"},
            timeout_seconds=120,
            poll_interval_seconds=2.0,
        )
        self.assertEqual(result.status, "success")

    def test_invite_user_operation_calls_service_without_owner_or_repo(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "inviteUser",
                "githubOwner": "",
                "githubRepo": "",
                "githubOrganization": "octo-org",
                "githubInviteEmail": "user@example.com",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.invite_user",
                    return_value={"id": 9, "email": "user@example.com"},
                ) as mock_invite:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_invite.assert_called_once_with("octo-org", "user@example.com")
        self.assertEqual(result.status, "success")

    def test_get_user_issues_operation_calls_service_without_owner_or_repo(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getUserIssues",
                "githubOwner": "",
                "githubRepo": "",
                "githubState": "all",
                "githubPerPage": "50",
                "githubMentioned": "hubot",
                "githubLabelsFilter": "bug",
                "githubSort": "updated",
                "githubDirection": "asc",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.get_user_issues",
                    return_value=[],
                ) as mock_issues:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_issues.assert_called_once_with(
            state="all",
            per_page=50,
            mentioned="hubot",
            labels="bug",
            since=None,
            sort="updated",
            direction="asc",
        )
        self.assertEqual(result.status, "success")

    def _run_get_user_issues(
        self, github_data: dict, initial_inputs: dict
    ) -> tuple[object, MagicMock]:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, _ = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getUserIssues",
                "githubOwner": "",
                "githubRepo": "",
                **github_data,
            }
        )
        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with (
                patch("app.services.encryption.decrypt_config", return_value=_make_config()),
                patch(
                    "app.services.github_service.GitHubService.get_user_issues",
                    return_value=[],
                ) as mock_issues,
            ):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=initial_inputs)
        return result, mock_issues

    def test_get_user_issues_evaluates_state_expression(self) -> None:
        result, mock_issues = self._run_get_user_issues(
            {"githubState": "$input.state"},
            {"state": "closed"},
        )

        mock_issues.assert_called_once_with(
            state="closed",
            per_page=30,
            mentioned=None,
            labels=None,
            since=None,
            sort=None,
            direction=None,
        )
        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]

    def test_get_user_issues_empty_state_defaults_to_open(self) -> None:
        for state_override in ({"githubState": ""}, {"githubState": "   "}, {}):
            with self.subTest(state_override=state_override):
                result, mock_issues = self._run_get_user_issues(
                    state_override,
                    {"state": "closed"},
                )
                mock_issues.assert_called_once_with(
                    state="open",
                    per_page=30,
                    mentioned=None,
                    labels=None,
                    since=None,
                    sort=None,
                    direction=None,
                )
                self.assertEqual(result.status, "success")  # type: ignore[attr-defined]

    def test_get_user_issues_agent_tool_node_passes_agent_provided_state_unchanged(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes = [
            {
                "id": "start",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "start", "inputFields": [{"key": "text"}]},
            },
            {
                "id": "agent",
                "type": "agent",
                "position": {"x": 200, "y": 0},
                "data": {
                    "label": "agentNode",
                    "credentialId": "cred-llm",
                    "model": "gpt-4o-mini",
                    "systemInstruction": "You are helpful.",
                    "userMessage": "$input.text",
                    "tools": [],
                    "mcpConnections": [],
                    "skills": [],
                    "toolTimeoutSeconds": 30,
                    "maxToolIterations": 5,
                    "active": True,
                },
            },
            {
                "id": "github",
                "type": "github",
                "position": {"x": 200, "y": 200},
                "data": {
                    "label": "Fetch User Issues",
                    "credentialId": "cred-gh",
                    "githubOperation": "getUserIssues",
                    "githubOwner": "",
                    "githubRepo": "",
                    "githubState": "open",
                    "agentProvidedFields": ["githubState"],
                    "active": True,
                },
            },
            {
                "id": "out",
                "type": "output",
                "position": {"x": 450, "y": 0},
                "data": {"label": "out", "message": "$agentNode", "allowDownstream": False},
            },
        ]
        edges = [
            {"id": "e1", "source": "start", "target": "agent"},
            {"id": "e-tool", "source": "github", "target": "agent", "targetHandle": "tool-input"},
            {"id": "e2", "source": "agent", "target": "out"},
        ]

        llm_cred = MagicMock(encrypted_config="{}", type=CredentialType.openai)
        llm_cred.name = "OpenAI"
        github_cred = MagicMock(encrypted_config="{}", type=CredentialType.github)
        github_cred.name = "GitHub"

        captured_tool_schemas: list[list[dict]] = []

        async def fake_execute_llm_with_tools(**kwargs: object) -> dict:
            tools = kwargs["tools"]
            assert isinstance(tools, list)
            captured_tool_schemas.append(tools)
            github_tool = next(tool for tool in tools if tool["name"] == "fetch_user_issues")
            tool_executor = kwargs["tool_executor"]
            assert callable(tool_executor)
            tool_executor(github_tool, github_tool["name"], {"githubState": "closed"}, 30.0)
            return {
                "text": "done",
                "model": "gpt-4o-mini",
                "tool_calls": [],
                "usage": {},
                "elapsed_ms": 10.0,
            }

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.side_effect = [
                llm_cred,
                github_cred,
            ]
            mock_session.return_value = mock_db

            with (
                patch(
                    "app.services.encryption.decrypt_config",
                    side_effect=[{"api_key": "test-llm-key"}, _make_config()],
                ),
                patch(
                    "app.services.agent_memory_service.augment_system_instruction_with_memory",
                    side_effect=lambda si, *a, **kw: si,
                ),
                patch(
                    "app.services.llm_service.execute_llm_with_tools",
                    fake_execute_llm_with_tools,
                ),
                patch(
                    "app.services.github_service.GitHubService.get_user_issues",
                    return_value=[],
                ) as mock_issues,
            ):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(
                    workflow_id=uuid.uuid4(),
                    initial_inputs={"text": "list closed issues", "state": "open"},
                )

        github_tool = next(
            tool for tool in captured_tool_schemas[0] if tool["name"] == "fetch_user_issues"
        )
        self.assertIn("githubState", github_tool["parameters"]["properties"])
        mock_issues.assert_called_once_with(
            state="closed",
            per_page=30,
            mentioned=None,
            labels=None,
            since=None,
            sort=None,
            direction=None,
        )
        self.assertEqual(result.status, "success")

    def test_n8n_compatible_repository_and_user_alias_actions_call_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        cases = [
            (
                "getRepositoryIssues",
                "get_repository_issues",
                {
                    "githubOwner": "octo",
                    "githubRepo": "repo",
                    "githubState": "open",
                    "githubPerPage": "30",
                },
            ),
            (
                "getRepositoryPullRequests",
                "get_repository_pull_requests",
                {
                    "githubOwner": "octo",
                    "githubRepo": "repo",
                    "githubState": "open",
                    "githubPerPage": "30",
                },
            ),
            (
                "getUserRepositories",
                "get_user_repositories",
                {
                    "githubOwner": "octocat",
                    "githubRepo": "",
                    "githubPerPage": "30",
                },
            ),
        ]

        for operation, method_name, operation_data in cases:
            with self.subTest(operation=operation):
                nodes, edges, inputs = _make_github_workflow(
                    {
                        "credentialId": "cred-1",
                        "githubOperation": operation,
                        **operation_data,
                    }
                )
                with patch("app.db.session.SessionLocal") as mock_session:
                    mock_db = MagicMock()
                    mock_db.__enter__ = MagicMock(return_value=mock_db)
                    mock_db.__exit__ = MagicMock(return_value=False)
                    mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                        encrypted_config="{}",
                        type=CredentialType.github,
                    )
                    mock_session.return_value = mock_db

                    with (
                        patch(
                            "app.services.encryption.decrypt_config",
                            return_value=_make_config(),
                        ),
                        patch(
                            f"app.services.github_service.GitHubService.{method_name}",
                            return_value=[],
                        ) as mock_method,
                    ):
                        executor = WorkflowExecutor(
                            nodes=nodes,
                            edges=edges,
                            actor_user_id=uuid.uuid4(),
                        )
                        result = executor.execute(
                            workflow_id=uuid.uuid4(),
                            initial_inputs=inputs,
                        )

                mock_method.assert_called_once()
                self.assertEqual(result.status, "success")

    def test_invalid_credential_type_results_in_error(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getRepository",
                "githubOwner": "octo",
                "githubRepo": "repo",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.custom,
            )
            mock_session.return_value = mock_db

            executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
            result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(result.status, "error")
        github_result = next(
            (r for r in result.node_results if r["node_label"] == "githubNode"), None
        )
        self.assertIsNotNone(github_result)
        self.assertIn("github credential", github_result.get("error", "").lower())

    def test_update_issue_can_clear_labels_and_assignees(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "updateIssue",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubIssueNumber": "14",
                "githubLabels": "[]",
                "githubAssignees": "[]",
                "githubState": "closed",
                "githubStateReason": "completed",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.update_issue",
                    return_value={"number": 14, "title": "Issue"},
                ) as mock_update_issue:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_update_issue.assert_called_once_with(
            "octo",
            "repo",
            14,
            title=None,
            body=None,
            state="closed",
            state_reason="completed",
            labels=[],
            assignees=[],
        )
        self.assertEqual(result.status, "success")

    def test_lock_issue_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "lockIssue",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubIssueNumber": "14",
                "githubLockReason": "resolved",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.lock_issue",
                    return_value={
                        "issue_number": 14,
                        "locked": True,
                        "lock_reason": "resolved",
                    },
                ) as mock_lock_issue:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_lock_issue.assert_called_once_with(
            "octo",
            "repo",
            14,
            lock_reason="resolved",
        )
        self.assertEqual(result.status, "success")

    def test_lock_issue_rejects_invalid_reason(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "lockIssue",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubIssueNumber": "14",
                "githubLockReason": "invalid",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(result.status, "error")
        github_result = next(
            (item for item in result.node_results if item["node_label"] == "githubNode"),
            None,
        )
        self.assertIsNotNone(github_result)
        self.assertIn("lock reason", github_result.get("error", "").lower())

    def test_create_review_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "createReview",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubPullRequestNumber": "14",
                "githubReviewEvent": "REQUEST_CHANGES",
                "githubReviewBody": "Please fix $input.text",
                "githubCommitId": "abc123",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.create_review",
                    return_value={"id": 77, "state": "CHANGES_REQUESTED"},
                ) as mock_create_review:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_create_review.assert_called_once_with(
            "octo",
            "repo",
            14,
            "REQUEST_CHANGES",
            body="Please fix hello",
            commit_id="abc123",
        )
        self.assertEqual(result.status, "success")

    def test_list_reviews_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "listReviews",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubPullRequestNumber": "14",
                "githubPerPage": "50",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.list_reviews",
                    return_value=[{"id": 77}],
                ) as mock_list_reviews:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_list_reviews.assert_called_once_with("octo", "repo", 14, per_page=50)
        self.assertEqual(result.status, "success")

    def test_get_review_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "getReview",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubPullRequestNumber": "14",
                "githubReviewId": "77",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.get_review",
                    return_value={"id": 77, "state": "APPROVED"},
                ) as mock_get_review:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_get_review.assert_called_once_with("octo", "repo", 14, 77)
        self.assertEqual(result.status, "success")

    def test_update_review_operation_calls_service(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "updateReview",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubPullRequestNumber": "14",
                "githubReviewId": "77",
                "githubReviewBody": "Updated for $input.text",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.update_review",
                    return_value={"id": 77, "body": "Updated for hello"},
                ) as mock_update_review:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_update_review.assert_called_once_with(
            "octo",
            "repo",
            14,
            77,
            "Updated for hello",
        )
        self.assertEqual(result.status, "success")

    def test_create_review_requires_body_for_comment(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "createReview",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubPullRequestNumber": "14",
                "githubReviewEvent": "COMMENT",
                "githubReviewBody": "",
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(result.status, "error")
        github_result = next(
            (item for item in result.node_results if item["node_label"] == "githubNode"),
            None,
        )
        self.assertIsNotNone(github_result)
        self.assertIn("requires a body", github_result.get("error", "").lower())

    def test_update_release_passes_false_booleans_and_empty_body(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": "updateRelease",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubReleaseId": "7",
                "githubTagName": "v1.2.4",
                "githubTitle": "",
                "githubBody": "",
                "githubDraft": False,
                "githubPrerelease": False,
            }
        )

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db

            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.GitHubService.update_release",
                    return_value={"id": 7, "tag_name": "v1.2.4"},
                ) as mock_update_release:
                    executor = WorkflowExecutor(
                        nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                    )
                    result = executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        mock_update_release.assert_called_once_with(
            "octo",
            "repo",
            7,
            tag_name="v1.2.4",
            name="",
            body="",
            target_commitish=None,
            draft=False,
            prerelease=False,
        )
        self.assertEqual(result.status, "success")


def _make_paged_response(
    payload: object,
    link: str | None = None,
    status_code: int = 200,
) -> httpx.Response:
    request = httpx.Request("GET", "https://api.github.com/test")
    headers = {"Link": link} if link else {}
    return httpx.Response(status_code=status_code, json=payload, headers=headers, request=request)


_NEXT_WITH_AFTER = (
    "<https://api.github.com/repositories/1/issues?per_page=100&page=11&after=Y3Vyc29yOjE>; "
    'rel="next", <https://api.github.com/repositories/1/issues?per_page=100&page=40>; rel="last"'
)
_NEXT_PAGE_ONLY = (
    '<https://api.github.com/repositories/1/releases?per_page=30&page=3>; rel="next", '
    '<https://api.github.com/repositories/1/releases?per_page=30&page=9>; rel="last"'
)


class GitHubPaginationServiceTests(unittest.TestCase):
    def test_next_link_without_after_yields_page_cursor(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"id": 1}], _NEXT_PAGE_ONLY)
        service = GitHubService(_make_config(), client=client)

        service.list_releases("octo", "repo", per_page=30)

        self.assertEqual(service.last_next_cursor, "page=3")

    def test_next_link_with_after_prefers_the_cursor(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([], _NEXT_WITH_AFTER)
        service = GitHubService(_make_config(), client=client)

        service.list_issues("octo", "repo", per_page=100)

        self.assertEqual(service.last_next_cursor, "after=Y3Vyc29yOjE")

    def test_cursor_is_never_a_url(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response(
            [], '<https://evil.example/steal?page=2>; rel="next"'
        )
        service = GitHubService(_make_config(), client=client)

        service.list_releases("octo", "repo")

        self.assertEqual(service.last_next_cursor, "page=2")
        self.assertNotIn("evil", service.last_next_cursor or "")

    def test_last_page_has_no_cursor_and_resets_previous_one(self) -> None:
        client = MagicMock()
        client.request.side_effect = [
            _make_paged_response([{"id": 1}], _NEXT_PAGE_ONLY),
            _make_paged_response(
                [{"id": 2}],
                '<https://api.github.com/x?page=1>; rel="prev", '
                '<https://api.github.com/x?page=1>; rel="first"',
            ),
        ]
        service = GitHubService(_make_config(), client=client)

        service.list_releases("octo", "repo")
        self.assertEqual(service.last_next_cursor, "page=3")
        service.list_releases("octo", "repo", cursor="page=3")

        self.assertIsNone(service.last_next_cursor)

    def test_missing_link_header_means_no_more_pages(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"id": 1}])
        service = GitHubService(_make_config(), client=client)

        service.list_workflows("octo", "repo")

        self.assertIsNone(service.last_next_cursor)

    def test_page_cursor_is_sent_as_page_parameter(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([])
        service = GitHubService(_make_config(), client=client)

        service.list_pull_requests("octo", "repo", per_page=50, cursor="page=4")

        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["params"], {"state": "open", "per_page": 50, "page": "4"})

    def test_after_cursor_is_sent_without_page_parameter(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([])
        service = GitHubService(_make_config(), client=client)

        service.list_issues("octo", "repo", per_page=100, cursor="after=Y3Vyc29yOjE")

        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["params"]["after"], "Y3Vyc29yOjE")
        self.assertNotIn("page", kwargs["params"])

    def test_every_paged_list_method_accepts_a_cursor(self) -> None:
        calls = [
            lambda s: s.list_issues("o", "r", cursor="page=2"),
            lambda s: s.get_repository_issues("o", "r", cursor="page=2"),
            lambda s: s.list_pull_requests("o", "r", cursor="page=2"),
            lambda s: s.get_repository_pull_requests("o", "r", cursor="page=2"),
            lambda s: s.list_reviews("o", "r", 1, cursor="page=2"),
            lambda s: s.list_releases("o", "r", cursor="page=2"),
            lambda s: s.list_workflows("o", "r", cursor="page=2"),
            lambda s: s.list_organization_repositories("o", cursor="page=2"),
            lambda s: s.list_user_repositories("o", cursor="page=2"),
            lambda s: s.get_user_repositories("o", cursor="page=2"),
            lambda s: s.get_user_issues(cursor="page=2"),
        ]
        for index, call in enumerate(calls):
            with self.subTest(index=index):
                client = MagicMock()
                client.request.return_value = _make_paged_response([], _NEXT_PAGE_ONLY)
                service = GitHubService(_make_config(), client=client)

                call(service)

                _, kwargs = client.request.call_args
                self.assertEqual(kwargs["params"]["page"], "2")
                self.assertEqual(service.last_next_cursor, "page=3")

    def test_invalid_cursors_are_rejected_before_any_request(self) -> None:
        bad_cursors = [
            "page=0",
            "page=-1",
            "page=abc",
            "page=",
            "after=",
            "per_page=100",
            "state=all",
            "page=2&after=abc",
            "page=2&per_page=100",
            "https://evil.example/?page=2",
            "3",
            "x" * 2000,
        ]
        for cursor in bad_cursors:
            with self.subTest(cursor=cursor[:40]):
                client = MagicMock()
                service = GitHubService(_make_config(), client=client)

                with self.assertRaisesRegex(ValueError, "cursor is invalid"):
                    service.list_releases("octo", "repo", cursor=cursor)

                client.request.assert_not_called()

    def test_empty_cursor_requests_the_first_page(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([])
        service = GitHubService(_make_config(), client=client)

        service.list_releases("octo", "repo", cursor="  ")

        _, kwargs = client.request.call_args
        self.assertNotIn("page", kwargs["params"])
        self.assertNotIn("after", kwargs["params"])

    def test_short_issue_page_still_reports_more_when_pull_requests_were_filtered(self) -> None:
        raw_page = [{"number": n, "pull_request": {"url": "u"}} for n in range(1, 85)]
        raw_page += [{"number": n} for n in range(85, 101)]
        client = MagicMock()
        client.request.return_value = _make_paged_response(raw_page, _NEXT_WITH_AFTER)
        service = GitHubService(_make_config(), client=client)

        issues = service.list_issues("octo", "repo", per_page=100)

        self.assertEqual(len(issues), 16)
        self.assertEqual(service.last_next_cursor, "after=Y3Vyc29yOjE")

    def test_request_json_still_returns_body_only(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response({"full_name": "octo/repo"}, "<x>")
        service = GitHubService(_make_config(), client=client)

        self.assertEqual(service.get_repository("octo", "repo"), {"full_name": "octo/repo"})


class _GitHubExecutorHarness:
    def _run(self, github_data: dict, client: MagicMock, text: str = "hello") -> object:
        from app.services.workflow_executor import WorkflowExecutor

        nodes, edges, inputs = _make_github_workflow(
            {"credentialId": "cred-1", "githubOwner": "octo", "githubRepo": "repo", **github_data}
        )
        inputs["text"] = text
        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db
            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.build_guarded_http_client",
                    return_value=client,
                ):
                    with patch("app.services.github_service.guard_http_url"):
                        executor = WorkflowExecutor(
                            nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()
                        )
                        return executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

    @staticmethod
    def _github_output(result: object) -> dict:
        node = next(
            item
            for item in result.node_results  # type: ignore[attr-defined]
            if item["node_label"] == "githubNode"
        )
        return node["output"]


class GitHubPaginationExecutorTests(_GitHubExecutorHarness, unittest.TestCase):
    def test_list_issues_output_reports_has_more_and_next_cursor(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"number": 1}], _NEXT_WITH_AFTER)

        result = self._run({"githubOperation": "listIssues", "githubPerPage": "100"}, client)

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        output = self._github_output(result)
        self.assertEqual(output["count"], 1)
        self.assertTrue(output["has_more"])
        self.assertEqual(output["next_cursor"], "after=Y3Vyc29yOjE")

    def test_last_page_output_has_no_more(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"id": 1}])

        result = self._run({"githubOperation": "listReleases"}, client)

        output = self._github_output(result)
        self.assertFalse(output["has_more"])
        self.assertIsNone(output["next_cursor"])

    def test_cursor_input_continues_from_the_previous_page(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"id": 1}], _NEXT_PAGE_ONLY)

        result = self._run(
            {"githubOperation": "listReleases", "githubCursor": "page=2"},
            client,
        )

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["params"]["page"], "2")
        self.assertEqual(self._github_output(result)["next_cursor"], "page=3")

    def test_cursor_input_accepts_an_expression(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([])

        result = self._run(
            {"githubOperation": "listReleases", "githubCursor": "$input.text"},
            client,
            text="page=4",
        )

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        _, kwargs = client.request.call_args
        self.assertEqual(kwargs["params"]["page"], "4")

    def test_invalid_cursor_fails_the_node_without_calling_github(self) -> None:
        client = MagicMock()

        result = self._run(
            {"githubOperation": "listReleases", "githubCursor": "$input.text"},
            client,
            text="https://evil.example/?page=2",
        )

        self.assertEqual(result.status, "error")  # type: ignore[attr-defined]
        client.request.assert_not_called()

    def test_stale_cursor_on_a_non_list_operation_is_ignored(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response({"full_name": "octo/repo"})

        result = self._run(
            {"githubOperation": "getRepository", "githubCursor": "not-a-cursor"},
            client,
        )

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        self.assertNotIn("has_more", self._github_output(result))

    def test_existing_output_keys_are_unchanged(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response([{"number": 1}])

        result = self._run({"githubOperation": "listIssues"}, client)

        output = self._github_output(result)
        for key in ("success", "operation", "issues", "count"):
            self.assertIn(key, output)


def _page_link(page: int | None) -> str | None:
    if page is None:
        return None
    return f'<https://api.github.com/repositories/1/releases?page={page}>; rel="next"'


class GitHubReturnAllTests(_GitHubExecutorHarness, unittest.TestCase):
    def _paged_client(self, pages: list[list[dict]]) -> MagicMock:
        client = MagicMock()
        responses = []
        for index, items in enumerate(pages):
            has_next = index + 1 < len(pages)
            responses.append(
                _make_paged_response(items, _page_link(index + 2 if has_next else None))
            )
        client.request.side_effect = responses
        return client

    def test_return_all_follows_next_until_the_last_page(self) -> None:
        client = self._paged_client([[{"id": 1}, {"id": 2}], [{"id": 3}], [{"id": 4}]])

        result = self._run({"githubOperation": "listReleases", "githubReturnAll": True}, client)

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        output = self._github_output(result)
        self.assertEqual([item["id"] for item in output["releases"]], [1, 2, 3, 4])
        self.assertEqual(output["count"], 4)
        self.assertFalse(output["has_more"])
        self.assertIsNone(output["next_cursor"])
        pages = [call.kwargs["params"].get("page") for call in client.request.call_args_list]
        self.assertEqual(pages, [None, "2", "3"])

    def test_return_all_accepts_the_string_form_of_the_toggle(self) -> None:
        client = self._paged_client([[{"id": 1}], [{"id": 2}]])

        result = self._run({"githubOperation": "listReleases", "githubReturnAll": "true"}, client)

        self.assertEqual(self._github_output(result)["count"], 2)

    def test_return_all_starts_from_the_cursor_when_one_is_given(self) -> None:
        client = self._paged_client([[{"id": 5}], [{"id": 6}]])

        result = self._run(
            {
                "githubOperation": "listReleases",
                "githubReturnAll": True,
                "githubCursor": "page=5",
            },
            client,
        )

        self.assertEqual(self._github_output(result)["count"], 2)
        first = client.request.call_args_list[0].kwargs["params"]
        self.assertEqual(first["page"], "5")

    def test_return_all_off_requests_a_single_page(self) -> None:
        client = self._paged_client([[{"id": 1}], [{"id": 2}]])

        result = self._run({"githubOperation": "listReleases", "githubReturnAll": False}, client)

        output = self._github_output(result)
        self.assertEqual(output["count"], 1)
        self.assertTrue(output["has_more"])
        self.assertEqual(output["next_cursor"], "page=2")
        self.assertEqual(client.request.call_count, 1)

    def test_return_all_requests_100_per_page_whatever_per_page_says(self) -> None:
        client = self._paged_client([[{"id": 1}], [{"id": 2}]])

        self._run(
            {"githubOperation": "listReleases", "githubReturnAll": True, "githubPerPage": "30"},
            client,
        )

        per_page = [call.kwargs["params"]["per_page"] for call in client.request.call_args_list]
        self.assertEqual(per_page, [100, 100])

    def test_per_page_is_kept_when_return_all_is_off(self) -> None:
        client = self._paged_client([[{"id": 1}], [{"id": 2}]])

        self._run({"githubOperation": "listReleases", "githubPerPage": "30"}, client)

        self.assertEqual(client.request.call_args.kwargs["params"]["per_page"], 30)

    def test_return_all_stops_at_the_cap_and_reports_the_rest(self) -> None:
        client = self._paged_client([[{"id": n}] * 2 for n in range(10)])

        with patch(
            "app.services.node_execution.nodes.github_node.RETURN_ALL_MAX_ITEMS",
            5,
        ):
            result = self._run({"githubOperation": "listReleases", "githubReturnAll": True}, client)

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        output = self._github_output(result)
        self.assertEqual(output["count"], 6)
        self.assertTrue(output["has_more"])
        self.assertEqual(output["next_cursor"], "page=4")
        self.assertEqual(client.request.call_count, 3)

    def test_return_all_stops_at_the_page_limit_even_when_pages_are_empty(self) -> None:
        client = MagicMock()
        client.request.side_effect = lambda *a, **k: _make_paged_response([], _page_link(2))

        with patch(
            "app.services.node_execution.nodes.github_node.RETURN_ALL_MAX_PAGES",
            4,
        ):
            result = self._run({"githubOperation": "listReleases", "githubReturnAll": True}, client)

        output = self._github_output(result)
        self.assertEqual(client.request.call_count, 4)
        self.assertTrue(output["has_more"])

    def test_return_all_keeps_following_when_a_page_is_only_pull_requests(self) -> None:
        client = MagicMock()
        only_prs = [{"number": n, "pull_request": {"url": "u"}} for n in range(3)]
        client.request.side_effect = [
            _make_paged_response(only_prs, _page_link(2)),
            _make_paged_response([{"number": 10}]),
        ]

        result = self._run({"githubOperation": "listIssues", "githubReturnAll": True}, client)

        output = self._github_output(result)
        self.assertEqual([item["number"] for item in output["issues"]], [10])
        self.assertFalse(output["has_more"])

    def test_return_all_checks_for_cancellation_between_pages(self) -> None:
        import threading

        from app.services.workflow_executor import WorkflowCancelledError, WorkflowExecutor

        cancel_event = threading.Event()
        client = MagicMock()

        def respond(*args: object, **kwargs: object) -> httpx.Response:
            cancel_event.set()
            return _make_paged_response([{"id": 1}], _page_link(2))

        client.request.side_effect = respond
        nodes, edges, inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOwner": "octo",
                "githubRepo": "repo",
                "githubOperation": "listReleases",
                "githubReturnAll": True,
            }
        )
        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}", type=CredentialType.github
            )
            mock_session.return_value = mock_db
            with patch("app.services.encryption.decrypt_config", return_value=_make_config()):
                with patch(
                    "app.services.github_service.build_guarded_http_client", return_value=client
                ):
                    with patch("app.services.github_service.guard_http_url"):
                        executor = WorkflowExecutor(
                            nodes=nodes,
                            edges=edges,
                            actor_user_id=uuid.uuid4(),
                            cancel_event=cancel_event,
                        )
                        with self.assertRaises(WorkflowCancelledError):
                            executor.execute(workflow_id=uuid.uuid4(), initial_inputs=inputs)

        self.assertEqual(client.request.call_count, 1)

    def test_return_all_is_ignored_for_non_list_operations(self) -> None:
        client = MagicMock()
        client.request.return_value = _make_paged_response({"full_name": "octo/repo"})

        result = self._run({"githubOperation": "getRepository", "githubReturnAll": True}, client)

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        self.assertEqual(client.request.call_count, 1)


class GitHubNodeBlankFieldTests(_PinnedGitHubDnsTestCase):
    """A blank optional field stays blank instead of becoming the whole input context."""

    def _run(self, operation: str, fields: dict) -> dict:
        from app.services.workflow_executor import WorkflowExecutor

        calls: dict = {}

        def recorder(name: str, result: object):  # noqa: ANN202
            def call(_self: object, *args: object, **kwargs: object) -> object:
                calls[name] = {"args": args, "kwargs": kwargs}
                return result

            return call

        nodes = [
            {
                "id": "start",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "start", "inputFields": [{"key": "title"}]},
            },
            {
                "id": "gh",
                "type": "github",
                "position": {"x": 200, "y": 0},
                "data": {
                    "label": "gh",
                    "credentialId": "cred-1",
                    "githubOperation": operation,
                    "githubOwner": "acme",
                    "githubRepo": "site",
                    **fields,
                },
            },
        ]
        edges = [{"id": "e1", "source": "start", "target": "gh"}]
        db = MagicMock()
        db.__enter__ = MagicMock(return_value=db)
        db.__exit__ = MagicMock(return_value=False)
        cred = MagicMock(encrypted_config="{}")
        cred.type = CredentialType.github
        db.query.return_value.filter.return_value.first.return_value = cred
        with (
            patch("app.db.session.SessionLocal", return_value=db),
            patch("app.services.encryption.decrypt_config", return_value=_make_config()),
            patch.object(GitHubService, "create_issue", recorder("create_issue", {"number": 1})),
            patch.object(GitHubService, "create_release", recorder("create_release", {"id": 1})),
            patch.object(GitHubService, "list_files", recorder("list_files", {"items": []})),
            patch.object(GitHubService, "get_file", recorder("get_file", {"content": "x"})),
        ):
            result = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()).execute(
                workflow_id=uuid.uuid4(),
                initial_inputs={
                    "headers": {"x-signature": "whsec_test"},
                    "query": {},
                    "body": {"title": "Checkout fails"},
                },
            )
        row = next(r for r in result.node_results if r["node_label"] == "gh")
        self.assertEqual(row["status"], "success", row.get("error"))
        return calls

    def test_an_issue_without_a_body_is_created_without_one(self) -> None:
        calls = self._run("createIssue", {"githubTitle": "$start.body.title"})

        self.assertEqual(calls["create_issue"]["args"][2], "Checkout fails")
        self.assertIsNone(calls["create_issue"]["kwargs"]["body"])

    def test_a_release_without_name_body_or_branch_leaves_them_unset(self) -> None:
        calls = self._run("createRelease", {"githubTagName": "v1.2.0"})

        kwargs = calls["create_release"]["kwargs"]
        self.assertIsNone(kwargs["name"])
        self.assertIsNone(kwargs["body"])
        self.assertIsNone(kwargs["target_commitish"])

    def test_list_files_without_a_path_lists_the_root(self) -> None:
        calls = self._run("listFiles", {})

        self.assertEqual(calls["list_files"]["kwargs"]["path"], "")
        self.assertIsNone(calls["list_files"]["kwargs"]["ref"])

    def test_get_file_without_a_branch_reads_the_default_branch(self) -> None:
        calls = self._run("getFile", {"githubFilePath": "README.md"})

        self.assertIsNone(calls["get_file"]["kwargs"]["ref"])


class GitHubSortAndDirectionTests(_PinnedGitHubDnsTestCase):
    """Expression evaluation and passthrough for githubSort and githubDirection."""

    _LIST_OPERATIONS = (
        ("listIssues", "/repos/octo/repo/issues"),
        ("getRepositoryIssues", "/repos/octo/repo/issues"),
        ("listPullRequests", "/repos/octo/repo/pulls"),
        ("getRepositoryPullRequests", "/repos/octo/repo/pulls"),
        ("getUserIssues", "/issues"),
    )

    def _run_list_request(
        self,
        operation: str,
        fields: dict[str, Any],
        initial_inputs: dict[str, Any] | None = None,
    ) -> tuple[object, dict[str, Any]]:
        from app.services.workflow_executor import WorkflowExecutor

        client = MagicMock()
        client.request.return_value = _make_paged_response([])
        nodes, edges, default_inputs = _make_github_workflow(
            {
                "credentialId": "cred-1",
                "githubOperation": operation,
                "githubOwner": "" if operation == "getUserIssues" else "octo",
                "githubRepo": "" if operation == "getUserIssues" else "repo",
                **fields,
            }
        )
        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
                encrypted_config="{}",
                type=CredentialType.github,
            )
            mock_session.return_value = mock_db
            with (
                patch("app.services.encryption.decrypt_config", return_value=_make_config()),
                patch(
                    "app.services.github_service.build_guarded_http_client",
                    return_value=client,
                ),
            ):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(
                    workflow_id=uuid.uuid4(),
                    initial_inputs=initial_inputs if initial_inputs is not None else default_inputs,
                )

        self.assertEqual(result.status, "success")  # type: ignore[attr-defined]
        self.assertEqual(client.request.call_count, 1)
        call = client.request.call_args
        return call.args[1], call.kwargs["params"]

    def test_all_five_list_operations_evaluate_sort_and_direction_expressions(self) -> None:
        for operation, expected_path in self._LIST_OPERATIONS:
            with self.subTest(operation=operation):
                url, params = self._run_list_request(
                    operation,
                    {"githubSort": "$input.sort", "githubDirection": "$input.direction"},
                    {"sort": "updated", "direction": "asc"},
                )
                self.assertTrue(str(url).endswith(expected_path))
                self.assertEqual(params["sort"], "updated")
                self.assertEqual(params["direction"], "asc")

    def test_literal_sort_and_direction_values_pass_through_unchanged(self) -> None:
        sort_values = ("created", "updated", "comments", "popularity", "long-running")
        direction_values = ("asc", "desc")
        for operation, _ in (
            ("listIssues", "/repos/octo/repo/issues"),
            ("listPullRequests", "/repos/octo/repo/pulls"),
            ("getUserIssues", "/issues"),
        ):
            for sort_value in sort_values:
                for direction_value in direction_values:
                    with self.subTest(
                        operation=operation,
                        sort=sort_value,
                        direction=direction_value,
                    ):
                        _, params = self._run_list_request(
                            operation,
                            {"githubSort": sort_value, "githubDirection": direction_value},
                        )
                        self.assertEqual(params["sort"], sort_value)
                        self.assertEqual(params["direction"], direction_value)

    def test_blank_or_missing_sort_and_direction_send_no_query_params(self) -> None:
        for operation, _ in self._LIST_OPERATIONS:
            for fields in (
                {},
                {"githubSort": "", "githubDirection": ""},
                {"githubSort": "   ", "githubDirection": "   "},
            ):
                with self.subTest(operation=operation, fields=fields):
                    _, params = self._run_list_request(
                        operation,
                        fields,
                        {"sort": "updated", "direction": "desc"},
                    )
                    self.assertNotIn("sort", params)
                    self.assertNotIn("direction", params)

    def test_agent_tool_node_passes_agent_provided_sort_unchanged(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor

        nodes = [
            {
                "id": "start",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "start", "inputFields": [{"key": "text"}]},
            },
            {
                "id": "agent",
                "type": "agent",
                "position": {"x": 200, "y": 0},
                "data": {
                    "label": "agentNode",
                    "credentialId": "cred-llm",
                    "model": "gpt-4o-mini",
                    "systemInstruction": "You are helpful.",
                    "userMessage": "$input.text",
                    "tools": [],
                    "mcpConnections": [],
                    "skills": [],
                    "toolTimeoutSeconds": 30,
                    "maxToolIterations": 5,
                    "active": True,
                },
            },
            {
                "id": "github",
                "type": "github",
                "position": {"x": 200, "y": 200},
                "data": {
                    "label": "List Repo Pulls",
                    "credentialId": "cred-gh",
                    "githubOperation": "listPullRequests",
                    "githubOwner": "octo",
                    "githubRepo": "repo",
                    "githubSort": "created",
                    "agentProvidedFields": ["githubSort"],
                    "active": True,
                },
            },
            {
                "id": "out",
                "type": "output",
                "position": {"x": 450, "y": 0},
                "data": {"label": "out", "message": "$agentNode", "allowDownstream": False},
            },
        ]
        edges = [
            {"id": "e1", "source": "start", "target": "agent"},
            {"id": "e-tool", "source": "github", "target": "agent", "targetHandle": "tool-input"},
            {"id": "e2", "source": "agent", "target": "out"},
        ]

        llm_cred = MagicMock(encrypted_config="{}", type=CredentialType.openai)
        llm_cred.name = "OpenAI"
        github_cred = MagicMock(encrypted_config="{}", type=CredentialType.github)
        github_cred.name = "GitHub"

        captured_tool_schemas: list[list[dict]] = []

        async def fake_execute_llm_with_tools(**kwargs: object) -> dict:
            tools = kwargs["tools"]
            assert isinstance(tools, list)
            captured_tool_schemas.append(tools)
            github_tool = next(tool for tool in tools if tool["name"] == "list_repo_pulls")
            tool_executor = kwargs["tool_executor"]
            assert callable(tool_executor)
            tool_executor(github_tool, github_tool["name"], {"githubSort": "comments"}, 30.0)
            return {
                "text": "done",
                "model": "gpt-4o-mini",
                "tool_calls": [],
                "usage": {},
                "elapsed_ms": 10.0,
            }

        with patch("app.db.session.SessionLocal") as mock_session:
            mock_db = MagicMock()
            mock_db.__enter__ = MagicMock(return_value=mock_db)
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_db.query.return_value.filter.return_value.first.side_effect = [
                llm_cred,
                github_cred,
            ]
            mock_session.return_value = mock_db

            with (
                patch(
                    "app.services.encryption.decrypt_config",
                    side_effect=[{"api_key": "test-llm-key"}, _make_config()],
                ),
                patch(
                    "app.services.agent_memory_service.augment_system_instruction_with_memory",
                    side_effect=lambda si, *a, **kw: si,
                ),
                patch(
                    "app.services.llm_service.execute_llm_with_tools",
                    fake_execute_llm_with_tools,
                ),
                patch(
                    "app.services.github_service.GitHubService.list_pull_requests",
                    return_value=[],
                ) as mock_pulls,
            ):
                executor = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4())
                result = executor.execute(
                    workflow_id=uuid.uuid4(),
                    initial_inputs={"text": "list pulls"},
                )

        github_tool = next(
            tool for tool in captured_tool_schemas[0] if tool["name"] == "list_repo_pulls"
        )
        self.assertIn("githubSort", github_tool["parameters"]["properties"])
        mock_pulls.assert_called_once_with(
            "octo",
            "repo",
            state="open",
            per_page=30,
            sort="comments",
            direction=None,
        )
        self.assertEqual(result.status, "success")
