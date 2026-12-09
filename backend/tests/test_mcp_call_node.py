"""Unit tests for mcpCall node executor logic."""

import unittest
from unittest.mock import MagicMock, patch

from app.services.workflow_executor import WorkflowExecutor

CONNECTION = {
    "id": "conn1",
    "transport": "sse",
    "url": "http://localhost:3000/sse",
    "timeoutSeconds": 30,
}


def _make_executor(node_data: dict) -> WorkflowExecutor:
    """Build a minimal WorkflowExecutor with a single mcpCall node."""
    node_id = "node_mcp1"
    nodes = [{"id": node_id, "type": "mcpCall", "data": node_data}]
    return WorkflowExecutor(nodes=nodes, edges=[])


class MCPCallNodeTests(unittest.TestCase):
    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_basic_tool_call(self, mock_exec: MagicMock) -> None:
        """execute_mcp_tool is called with correct args; result wrapped in {'result': ...}."""
        mock_exec.return_value = {"key": "value"}
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "search",
                "toolArguments": {"query": "hello"},
                "timeoutSeconds": 30,
            }
        )
        result = executor.execute_node("node_mcp1", {})
        mock_exec.assert_called_once_with(CONNECTION, "search", {"query": "hello"}, 30.0)
        self.assertEqual(result.output["result"], {"key": "value"})

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_json_result_already_unwrapped(self, mock_exec: MagicMock) -> None:
        """execute_mcp_tool returns a dict (already unwrapped); node wraps it in result key."""
        mock_exec.return_value = {"answer": 42}
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "calculate",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        result = executor.execute_node("node_mcp1", {})
        self.assertIsInstance(result.output["result"], dict)
        self.assertEqual(result.output["result"]["answer"], 42)

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_string_result_passthrough(self, mock_exec: MagicMock) -> None:
        """When tool returns plain text, result.output['result'] is that string."""
        mock_exec.return_value = "plain text response"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "greet",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        result = executor.execute_node("node_mcp1", {})
        self.assertEqual(result.output["result"], "plain text response")

    def test_missing_tool_raises(self) -> None:
        """selectedTool='' causes the node to fail with a ValueError."""
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        result = executor.execute_node("node_mcp1", {})
        self.assertEqual(result.status, "error")
        self.assertIn("requires a tool", str(result.error))

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_dsl_arguments_resolved(self, mock_exec: MagicMock) -> None:
        """DSL expression in toolArguments is resolved against inputs before calling the tool."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "search",
                "toolArguments": {"query": "$userInput.body.text"},
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"text": "hello world"}}}
        executor.node_outputs["node_mcp1"] = {}
        executor.label_to_output["userInput"] = {"body": {"text": "hello world"}}
        executor.execute_node("node_mcp1", inputs)
        resolved_args = mock_exec.call_args[0][2]
        self.assertEqual(resolved_args["query"], "hello world")

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_dsl_argument_preserves_array_type(self, mock_exec: MagicMock) -> None:
        """Full-expression tool arguments keep arrays instead of becoming JSON strings."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "search",
                "toolArguments": {"terms": "$userInput.body.terms"},
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"terms": ["alpha", "beta"]}}}
        executor.label_to_output["userInput"] = {"body": {"terms": ["alpha", "beta"]}}
        executor.execute_node("node_mcp1", inputs)
        resolved_args = mock_exec.call_args[0][2]
        self.assertEqual(resolved_args["terms"], ["alpha", "beta"])

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_json_argument_with_nested_dsl_values_resolved(self, mock_exec: MagicMock) -> None:
        """JSON array/object argument strings may contain expression values."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "search",
                "toolArguments": {
                    "payload": (
                        '{"filters":["open","$userInput.body.status"],'
                        '"limit":"$userInput.body.limit"}'
                    ),
                },
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"status": "urgent", "limit": 3}}}
        executor.label_to_output["userInput"] = {"body": {"status": "urgent", "limit": 3}}
        executor.execute_node("node_mcp1", inputs)
        resolved_args = mock_exec.call_args[0][2]
        self.assertEqual(
            resolved_args["payload"],
            {"filters": ["open", "urgent"], "limit": 3},
        )

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_connection_args_and_env_expressions_resolved(self, mock_exec: MagicMock) -> None:
        """Agent/MCP connection config resolves env values and stdio args recursively."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    **CONNECTION,
                    "transport": "stdio",
                    "args": '["--token", "$userInput.body.token"]',
                    "env": '{"TOKEN":"$userInput.body.token"}',
                },
                "selectedTool": "search",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"token": "secret-token"}}}
        executor.label_to_output["userInput"] = {"body": {"token": "secret-token"}}
        executor.execute_node("node_mcp1", inputs)
        resolved_connection = mock_exec.call_args[0][0]
        self.assertEqual(resolved_connection["args"], ["--token", "secret-token"])
        self.assertEqual(resolved_connection["env"], {"TOKEN": "secret-token"})

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_connection_timeout_overrides_node_timeout(self, mock_exec: MagicMock) -> None:
        """The MCP connection timeout governs a direct tool call."""
        mock_exec.return_value = None
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {**CONNECTION, "timeoutSeconds": 120},
                "selectedTool": "ping",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        executor.execute_node("node_mcp1", {})
        passed_timeout = mock_exec.call_args[0][3]
        self.assertEqual(passed_timeout, 120.0)

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_default_timeout_when_missing(self, mock_exec: MagicMock) -> None:
        """When timeoutSeconds is absent, defaults to 30.0."""
        mock_exec.return_value = None
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": CONNECTION,
                "selectedTool": "ping",
                "toolArguments": {},
            }
        )
        executor.execute_node("node_mcp1", {})
        passed_timeout = mock_exec.call_args[0][3]
        self.assertEqual(passed_timeout, 30.0)

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_documented_quoted_form_unchanged(self, mock_exec: MagicMock) -> None:
        """Quoted JSON expressions resolve without adding extra quote characters."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    **CONNECTION,
                    "transport": "stdio",
                    "command": "npx",
                    "args": '["--token", "$userInput.body.token"]',
                    "env": '{"API_KEY": "$userInput.body.token"}',
                },
                "selectedTool": "search",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"token": "s3cr3t"}}}
        executor.label_to_output["userInput"] = {"body": {"token": "s3cr3t"}}
        result = executor.execute_node("node_mcp1", inputs)
        self.assertEqual(result.status, "success", result.error)
        resolved_connection = mock_exec.call_args[0][0]
        self.assertEqual(resolved_connection["args"], ["--token", "s3cr3t"])
        self.assertEqual(resolved_connection["env"], {"API_KEY": "s3cr3t"})

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_mixed_quoted_and_unquoted_json_expressions_resolved(
        self, mock_exec: MagicMock
    ) -> None:
        """Mixed quoted + unquoted JSON expressions parse first and resolve per value."""
        mock_exec.return_value = "ok"
        executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    "id": "conn1",
                    "transport": "stdio",
                    "command": "npx",
                    "args": '["--token", $userInput.body.token, "--region", "$userInput.body.region"]',
                    "env": '{"API_KEY": "$userInput.body.token", "REGION": $userInput.body.region}',
                },
                "selectedTool": "search",
                "toolArguments": {},
                "timeoutSeconds": 30,
            }
        )
        inputs = {"userInput": {"body": {"token": "s3cr3t", "region": "us-east-1"}}}
        executor.label_to_output["userInput"] = {"body": {"token": "s3cr3t", "region": "us-east-1"}}
        result = executor.execute_node("node_mcp1", inputs)
        self.assertEqual(result.status, "success", result.error)
        resolved_connection = mock_exec.call_args[0][0]
        self.assertEqual(
            resolved_connection["env"],
            {"API_KEY": "s3cr3t", "REGION": "us-east-1"},
        )
        self.assertEqual(
            resolved_connection["args"],
            ["--token", "s3cr3t", "--region", "us-east-1"],
        )

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_injection_payload_does_not_add_keys_or_args(self, mock_exec: MagicMock) -> None:
        """Run data containing quotes/JSON delimiters stays inside its single value."""
        mock_exec.return_value = "ok"
        payload = 'k", "OTHER": "x'

        stdio_executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    "id": "conn1",
                    "transport": "stdio",
                    "command": "npx",
                    "args": '["--token", $userInput.body.token]',
                    "env": '{"API_KEY": "$userInput.body.token", "REGION": $userInput.body.region}',
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        inputs = {"userInput": {"body": {"token": payload, "region": payload}}}
        stdio_executor.label_to_output["userInput"] = {
            "body": {"token": payload, "region": payload}
        }
        stdio_result = stdio_executor.execute_node("node_mcp1", inputs)
        self.assertEqual(stdio_result.status, "success", stdio_result.error)
        stdio_conn = mock_exec.call_args[0][0]
        self.assertEqual(stdio_conn["env"], {"API_KEY": payload, "REGION": payload})
        self.assertNotIn("OTHER", stdio_conn["env"])
        self.assertEqual(stdio_conn["args"], ["--token", payload])

        sse_executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    **CONNECTION,
                    "headers": '{"Authorization": $userInput.body.token}',
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        sse_executor.label_to_output["userInput"] = {"body": {"token": payload}}
        sse_result = sse_executor.execute_node("node_mcp1", inputs)
        self.assertEqual(sse_result.status, "success", sse_result.error)
        sse_conn = mock_exec.call_args[0][0]
        self.assertEqual(sse_conn["headers"], {"Authorization": payload})
        self.assertNotIn("OTHER", sse_conn["headers"])

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_standalone_expressions_in_headers_args_env(self, mock_exec: MagicMock) -> None:
        """Standalone $ expressions resolve cleanly for headers, args, and env."""
        mock_exec.return_value = "ok"
        inputs = {
            "trigger": {
                "headers": {"Authorization": "Bearer tok"},
                "args": ["-y", "@pkg/server"],
                "env": {"API_KEY": "env-secret"},
            }
        }

        sse_executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    **CONNECTION,
                    "transport": "streamable_http",
                    "headers": "$trigger.headers",
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        sse_executor.label_to_output["trigger"] = inputs["trigger"]
        sse_result = sse_executor.execute_node("node_mcp1", inputs)
        self.assertEqual(sse_result.status, "success", sse_result.error)
        self.assertEqual(mock_exec.call_args[0][0]["headers"], {"Authorization": "Bearer tok"})

        stdio_executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    "id": "conn1",
                    "transport": "stdio",
                    "command": "npx",
                    "args": "$trigger.args",
                    "env": "$trigger.env",
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        stdio_executor.label_to_output["trigger"] = inputs["trigger"]
        stdio_result = stdio_executor.execute_node("node_mcp1", inputs)
        self.assertEqual(stdio_result.status, "success", stdio_result.error)
        stdio_conn = mock_exec.call_args[0][0]
        self.assertEqual(stdio_conn["args"], ["-y", "@pkg/server"])
        self.assertEqual(stdio_conn["env"], {"API_KEY": "env-secret"})

    @patch("app.services.mcp_tool_executor.execute_mcp_tool")
    def test_transport_ignores_leftover_fields_from_other_transports(
        self, mock_exec: MagicMock
    ) -> None:
        """Hidden leftover fields from inactive transports do not break the active transport."""
        mock_exec.return_value = "ok"

        stdio_executor = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    "id": "conn1",
                    "transport": "stdio",
                    "command": "npx",
                    "args": '["-y", "pkg"]',
                    "env": '{"TOKEN": "ok"}',
                    "url": "$missing.url",
                    "headers": "{broken-leftover-header",
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        stdio_result = stdio_executor.execute_node("node_mcp1", {})
        self.assertEqual(stdio_result.status, "success", stdio_result.error)

        for transport in ("sse", "streamable_http"):
            http_executor = _make_executor(
                {
                    "label": "mcpCall",
                    "connection": {
                        "id": "conn1",
                        "transport": transport,
                        "url": "http://localhost:3000/mcp",
                        "headers": '{"Authorization": "Bearer ok"}',
                        "args": "{broken-leftover-args",
                        "env": "$missing.env",
                    },
                    "selectedTool": "search",
                    "toolArguments": {},
                }
            )
            http_result = http_executor.execute_node("node_mcp1", {})
            self.assertEqual(http_result.status, "success", http_result.error)

    def test_invalid_connection_fields_fail_without_leaking_values(self) -> None:
        """Malformed JSON, unresolved standalone refs, or wrong types fail without leaking values."""
        secret_header = "Bearer top-secret-token"
        bad_headers = _make_executor(
            {
                "label": "mcpCall",
                "connection": {**CONNECTION, "headers": secret_header},
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        res = bad_headers.execute_node("node_mcp1", {})
        self.assertEqual(res.status, "error")
        self.assertIn("headers", str(res.error))
        self.assertNotIn(secret_header, str(res.error))

        unresolved_headers = _make_executor(
            {
                "label": "mcpCall",
                "connection": {**CONNECTION, "headers": "$trigger.missingHeaders"},
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        res_missing = unresolved_headers.execute_node("node_mcp1", {})
        self.assertEqual(res_missing.status, "error")
        self.assertIn("headers", str(res_missing.error))

        secret_env = "top-secret-env-value"
        wrong_type_env = _make_executor(
            {
                "label": "mcpCall",
                "connection": {
                    "id": "conn1",
                    "transport": "stdio",
                    "command": "npx",
                    "env": "$userInput.secretScalar",
                },
                "selectedTool": "search",
                "toolArguments": {},
            }
        )
        wrong_type_env.label_to_output["userInput"] = {"secretScalar": secret_env}
        res_env = wrong_type_env.execute_node(
            "node_mcp1", {"userInput": {"secretScalar": secret_env}}
        )
        self.assertEqual(res_env.status, "error")
        self.assertIn("env", str(res_env.error))
        self.assertNotIn(secret_env, str(res_env.error))


class AgentMcpConnectionTests(unittest.TestCase):
    def _make_agent_executor(self, mcp_connections: list[dict]) -> WorkflowExecutor:
        import uuid

        nodes = [
            {
                "id": "agent-1",
                "type": "agent",
                "data": {
                    "label": "Agent",
                    "model": "claude-3-5-sonnet-20241022",
                    "credentialId": "cred-1",
                    "tools": [],
                    "mcpConnections": mcp_connections,
                    "skills": [],
                    "toolTimeoutSeconds": 30,
                    "maxToolIterations": 5,
                    "systemInstruction": "You are helpful.",
                    "userMessage": "hello",
                    "active": True,
                },
            }
        ]
        ex = WorkflowExecutor(nodes=nodes, edges=[], workflow_id=uuid.uuid4())
        ex.actor_user_id = uuid.uuid4()
        return ex

    def test_agent_node_fails_when_mcp_connection_is_broken(self) -> None:
        """Broken MCP connection in Agent node fails the node instead of logging and skipping."""
        secret_token = "Bearer secret-header-value"
        ex = self._make_agent_executor(
            [
                {
                    "id": "conn-ok",
                    "label": "healthy-server",
                    "transport": "sse",
                    "url": "https://healthy.example.com/sse",
                },
                {
                    "id": "conn-bad",
                    "label": "broken-server",
                    "transport": "sse",
                    "url": "https://broken.example.com/sse",
                    "headers": secret_token,
                },
            ]
        )
        ex._list_mcp_tools = MagicMock(return_value=[{"name": "ok_tool", "_source": "mcp"}])  # type: ignore[method-assign]

        result = ex.execute_node("agent-1", {})
        self.assertEqual(result.status, "error")
        self.assertIn("broken-server", str(result.error))
        self.assertIn("headers", str(result.error))
        self.assertNotIn(secret_token, str(result.error))

    def test_agent_node_fails_when_mcp_connection_expression_is_unresolved(self) -> None:
        """Unresolved standalone expressions in Agent MCP connections fail the node."""
        ex = self._make_agent_executor(
            [
                {
                    "id": "conn-1",
                    "label": "auth-server",
                    "transport": "sse",
                    "url": "https://mcp.example.com/sse",
                    "headers": "$trigger.missingHeaders",
                }
            ]
        )
        ex._list_mcp_tools = MagicMock(return_value=[])  # type: ignore[method-assign]

        result = ex.execute_node("agent-1", {})
        self.assertEqual(result.status, "error")
        self.assertIn("auth-server", str(result.error))
        self.assertIn("headers", str(result.error))

    def test_agent_node_skips_unreachable_server_on_list_tools_failure(self) -> None:
        """If listing tools fails (e.g. server down/timeout), keep tools from other servers."""
        ex = self._make_agent_executor(
            [
                {
                    "id": "conn-down",
                    "label": "down-server",
                    "transport": "sse",
                    "url": "https://down.example.com/sse",
                },
                {
                    "id": "conn-up",
                    "label": "healthy-server",
                    "transport": "sse",
                    "url": "https://healthy.example.com/sse",
                },
            ]
        )

        def fake_list_tools(conn: dict, _timeout: float) -> list[dict]:
            if conn["id"] == "conn-down":
                raise TimeoutError("timed out")
            return [
                {
                    "name": "search",
                    "description": "Search docs",
                    "parameters": {"type": "object", "properties": {}},
                    "_source": "mcp",
                    "_connection": conn,
                    "_connection_id": "conn-up",
                    "_mcp_server": "healthy-server",
                }
            ]

        ex._list_mcp_tools = fake_list_tools  # type: ignore[method-assign]

        captured_tools: list[list[dict]] = []

        async def fake_exec_llm_with_tools(**kwargs):  # type: ignore[no-untyped-def]
            captured_tools.append(kwargs.get("tools", []))
            return {
                "text": "done",
                "model": "claude-3-5-sonnet-20241022",
                "tool_calls": [],
                "usage": {},
                "elapsed_ms": 5.0,
            }

        mock_cred = MagicMock()
        mock_cred.type = MagicMock()
        mock_cred.type.value = "anthropic"
        mock_cred.encrypted_config = b"enc"
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_cred
        mock_db.__enter__ = MagicMock(return_value=mock_db)
        mock_db.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.services.llm_service.execute_llm_with_tools", fake_exec_llm_with_tools),
            patch("app.db.session.SessionLocal", return_value=mock_db),
            patch("app.services.encryption.decrypt_config", return_value={"api_key": "k"}),
            patch(
                "app.services.agent_memory_service.augment_system_instruction_with_memory",
                side_effect=lambda si, *a, **kw: si,
            ),
        ):
            result = ex.execute_node("agent-1", {})

        self.assertEqual(result.status, "success", result.error)
        self.assertEqual([t["name"] for t in captured_tools[0]], ["search"])

    def test_agent_node_resolves_standalone_and_unquoted_mcp_connections(self) -> None:
        """Agent node resolves standalone and mixed quoted/unquoted MCP connection expressions."""
        ex = self._make_agent_executor(
            [
                {
                    "id": "conn-1",
                    "label": "api-server",
                    "transport": "streamable_http",
                    "url": "https://mcp.example.com/mcp",
                    "headers": "$trigger.headers",
                    "args": "{ignored-stdio-args",
                },
                {
                    "id": "conn-2",
                    "label": "stdio-server",
                    "transport": "stdio",
                    "command": "npx",
                    "args": '["--token", $trigger.token]',
                    "env": '{"API_KEY": "$trigger.token", "REGION": $trigger.region}',
                    "headers": "{ignored-http-headers",
                },
            ]
        )
        inputs = {
            "trigger": {
                "headers": {"Authorization": "Bearer tok"},
                "token": "s3cr3t",
                "region": "us-east-1",
            }
        }
        ex.label_to_output["trigger"] = inputs["trigger"]

        seen_connections: list[dict] = []

        def fake_list_tools(conn: dict, _timeout: float) -> list[dict]:
            seen_connections.append(conn)
            return []

        ex._list_mcp_tools = fake_list_tools  # type: ignore[method-assign]

        mock_cred = MagicMock()
        mock_cred.type = MagicMock()
        mock_cred.type.value = "anthropic"
        mock_cred.encrypted_config = b"enc"
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_cred
        mock_db.__enter__ = MagicMock(return_value=mock_db)
        mock_db.__exit__ = MagicMock(return_value=False)

        async def fake_exec_llm(**_kwargs):  # type: ignore[no-untyped-def]
            return {
                "text": "done",
                "model": "claude-3-5-sonnet-20241022",
                "tool_calls": [],
                "usage": {},
                "elapsed_ms": 5.0,
            }

        with (
            patch("app.services.llm_service.execute_llm", fake_exec_llm),
            patch("app.db.session.SessionLocal", return_value=mock_db),
            patch("app.services.encryption.decrypt_config", return_value={"api_key": "k"}),
            patch(
                "app.services.agent_memory_service.augment_system_instruction_with_memory",
                side_effect=lambda si, *a, **kw: si,
            ),
        ):
            result = ex.execute_node("agent-1", inputs)

        self.assertEqual(result.status, "success", result.error)
        self.assertEqual(len(seen_connections), 2)
        self.assertEqual(seen_connections[0]["headers"], {"Authorization": "Bearer tok"})
        self.assertEqual(seen_connections[1]["args"], ["--token", "s3cr3t"])
        self.assertEqual(seen_connections[1]["env"], {"API_KEY": "s3cr3t", "REGION": "us-east-1"})
