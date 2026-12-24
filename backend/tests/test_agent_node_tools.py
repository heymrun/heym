"""Unit tests for agent node tool connections (canvas nodes as LLM tools)."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock

from app.services.workflow_executor import WorkflowExecutor, _coerce_boolean


def _make_executor(nodes: dict, edges: list) -> WorkflowExecutor:
    """Minimal WorkflowExecutor with given nodes and edges, no DB."""
    ex = WorkflowExecutor.__new__(WorkflowExecutor)
    ex.nodes = nodes
    ex.edges = edges
    ex.node_results = {}
    ex.actor_user_id = None
    return ex


class TestBuildNodeToolSchemas(unittest.TestCase):
    def test_builds_schema_from_agent_provided_fields(self) -> None:
        agent_id = "agent-1"
        http_id = "http-1"
        nodes = {
            agent_id: {"type": "agent", "data": {"label": "My Agent"}},
            http_id: {
                "type": "http",
                "data": {
                    "label": "Fetch Data",
                    "curl": "curl https://fixed.com",
                    "agentProvidedFields": ["curl"],
                },
            },
        }
        edges = [{"source": http_id, "target": agent_id, "targetHandle": "tool-input"}]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)

        self.assertEqual(len(schemas), 1)
        self.assertEqual(schemas[0]["name"], "fetch_data")
        self.assertEqual(schemas[0]["_source"], "node_tool")
        self.assertEqual(schemas[0]["_node_id"], http_id)
        self.assertIn("curl", schemas[0]["parameters"]["properties"])
        self.assertEqual(schemas[0]["parameters"]["required"], ["curl"])

    def test_empty_agent_provided_fields_creates_parameterless_tool(self) -> None:
        agent_id = "agent-1"
        code_id = "code-1"
        nodes = {
            agent_id: {"type": "agent", "data": {"label": "Agent"}},
            code_id: {"type": "code", "data": {"label": "Run Script", "agentProvidedFields": []}},
        }
        edges = [{"source": code_id, "target": agent_id, "targetHandle": "tool-input"}]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)

        self.assertEqual(len(schemas), 1)
        self.assertEqual(schemas[0]["parameters"]["properties"], {})
        self.assertEqual(schemas[0]["parameters"]["required"], [])

    def test_ignores_non_tool_input_edges(self) -> None:
        agent_id = "agent-1"
        http_id = "http-1"
        nodes = {
            agent_id: {"type": "agent", "data": {"label": "Agent"}},
            http_id: {"type": "http", "data": {"label": "HTTP", "agentProvidedFields": ["curl"]}},
        }
        edges = [{"source": http_id, "target": agent_id, "targetHandle": "input"}]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)
        self.assertEqual(schemas, [])

    def test_name_collision_adds_numeric_suffix(self) -> None:
        agent_id = "agent-1"
        nodes = {
            agent_id: {"type": "agent", "data": {}},
            "http-1": {"type": "http", "data": {"label": "Fetch Data", "agentProvidedFields": []}},
            "http-2": {"type": "http", "data": {"label": "Fetch Data", "agentProvidedFields": []}},
        }
        edges = [
            {"source": "http-1", "target": agent_id, "targetHandle": "tool-input"},
            {"source": "http-2", "target": agent_id, "targetHandle": "tool-input"},
        ]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)
        names = [s["name"] for s in schemas]
        self.assertEqual(len(set(names)), 2)
        self.assertIn("fetch_data", names)
        self.assertIn("fetch_data_2", names)

    def test_missing_node_is_skipped(self) -> None:
        agent_id = "agent-1"
        nodes = {agent_id: {"type": "agent", "data": {}}}
        edges = [{"source": "ghost-node", "target": agent_id, "targetHandle": "tool-input"}]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)
        self.assertEqual(schemas, [])

    def test_new_integration_fields_are_exposed_as_tool_parameters(self) -> None:
        """Integration inputs selected in the UI are retained in each node tool schema."""
        agent_id = "agent-1"
        fields_by_node = {
            "discord-1": ["message", "username", "avatarUrl"],
            "github-1": ["githubOwner", "githubRepo", "githubTitle"],
            "googleMeet-1": [
                "gmCalendarId",
                "gmTimeZone",
                "gmStartDate",
                "gmEndDate",
                "gmIncludeBusyDetails",
                "gmEventId",
                "gmTitle",
                "gmDescription",
                "gmStartTime",
                "gmEndTime",
                "gmAttendees",
                "gmLocation",
            ],
            "outlookCalendar-1": [
                "ocCalendarId",
                "ocTimeZone",
                "ocStartDate",
                "ocEndDate",
                "ocIncludeBusyDetails",
                "ocEventId",
                "ocTitle",
                "ocDescription",
                "ocStartTime",
                "ocEndTime",
                "ocAttendees",
                "ocLocation",
                "ocTeamsMeeting",
            ],
            "linear-1": [
                "linearTeamId",
                "linearProjectId",
                "linearLimit",
                "linearAfter",
            ],
            "supabase-1": ["supabaseTable", "supabaseRows", "supabaseLimit"],
            "notion-1": ["notionDataSourceId", "notionProperties", "notionPageSize"],
            "sentry-1": ["sentryOrganizationSlug", "sentryIssueId", "sentryStatus"],
            "s3-1": ["s3Bucket", "s3Key", "s3MaxKeys"],
        }
        nodes = {agent_id: {"type": "agent", "data": {"label": "Agent"}}}
        edges = []
        for node_id, fields in fields_by_node.items():
            nodes[node_id] = {
                "type": node_id.split("-", maxsplit=1)[0],
                "data": {"label": node_id, "agentProvidedFields": fields},
            }
            edges.append({"source": node_id, "target": agent_id, "targetHandle": "tool-input"})

        schemas = _make_executor(nodes, edges)._build_node_tool_schemas(agent_id)
        fields_by_tool = {
            schema["_node_id"]: set(schema["parameters"]["properties"]) for schema in schemas
        }

        self.assertEqual(len(fields_by_tool), len(fields_by_node))
        for node_id, fields in fields_by_node.items():
            self.assertEqual(fields_by_tool[node_id], set(fields))

    def test_legacy_google_meet_busy_titles_remain_in_schema(self) -> None:
        agent_id = "agent-1"
        meet_id = "meet-1"
        nodes = {
            agent_id: {"type": "agent", "data": {"label": "Agent"}},
            meet_id: {
                "type": "googleMeet",
                "data": {
                    "label": "Read Calendar",
                    "agentProvidedFields": ["gmIncludeBusyTitles"],
                },
            },
        }
        edges = [{"source": meet_id, "target": agent_id, "targetHandle": "tool-input"}]
        ex = _make_executor(nodes, edges)

        schemas = ex._build_node_tool_schemas(agent_id)
        self.assertEqual(len(schemas), 1)
        self.assertIn("gmIncludeBusyTitles", schemas[0]["parameters"]["properties"])
        self.assertNotIn("gmIncludeBusyDetails", schemas[0]["parameters"]["properties"])
        self.assertEqual(schemas[0]["parameters"]["required"], ["gmIncludeBusyTitles"])


class TestExecuteNodeTool(unittest.TestCase):
    def _make_executor_with_execute(
        self, nodes: dict, edges: list, node_results: dict | None = None
    ) -> WorkflowExecutor:
        ex = _make_executor(nodes, edges)
        ex.node_results = node_results or {}
        ex.check_cancelled = MagicMock()
        return ex

    def test_merges_agent_args_into_node_data(self) -> None:
        from app.services.workflow_executor import NodeResult

        http_id = "http-1"
        nodes = {
            http_id: {
                "type": "http",
                "data": {
                    "label": "Fetch",
                    "curl": "curl https://fixed.com",
                    "agentProvidedFields": ["curl"],
                    "active": True,
                },
            }
        }
        ex = self._make_executor_with_execute(nodes, [])

        captured_data: list[dict] = []

        def fake_execute_node(node_id: str, inputs: dict, **kwargs) -> NodeResult:
            captured_data.append(dict(ex.nodes[node_id]["data"]))
            return NodeResult(
                node_id=node_id,
                node_label="Fetch",
                node_type="http",
                status="success",
                output={"body": "ok"},
                execution_time_ms=10.0,
            )

        ex.execute_node = fake_execute_node  # type: ignore[assignment]

        tool_def = {"_source": "node_tool", "_node_id": http_id}
        result = ex._execute_node_tool(tool_def, {"curl": "curl https://dynamic.com"})

        self.assertEqual(captured_data[0]["curl"], "curl https://dynamic.com")
        self.assertEqual(result, {"body": "ok"})
        # Original data restored after execution
        self.assertEqual(ex.nodes[http_id]["data"]["curl"], "curl https://fixed.com")

    def test_legacy_google_meet_busy_titles_are_passed_to_node(self) -> None:
        from app.services.workflow_executor import NodeResult

        meet_id = "meet-1"
        nodes = {
            meet_id: {
                "type": "googleMeet",
                "data": {
                    "label": "Read Calendar",
                    "agentProvidedFields": ["gmIncludeBusyTitles"],
                    "active": True,
                },
            }
        }
        ex = self._make_executor_with_execute(nodes, [])
        captured_data: list[dict] = []

        def fake_execute_node(node_id: str, inputs: dict, **kwargs) -> NodeResult:
            captured_data.append(dict(ex.nodes[node_id]["data"]))
            return NodeResult(
                node_id=node_id,
                node_label="Read Calendar",
                node_type="googleMeet",
                status="success",
                output={"status": "success"},
                execution_time_ms=10.0,
            )

        ex.execute_node = fake_execute_node  # type: ignore[assignment]
        tool_def = {"_source": "node_tool", "_node_id": meet_id}
        ex._execute_node_tool(tool_def, {"gmIncludeBusyTitles": True})

        self.assertIs(captured_data[0]["gmIncludeBusyTitles"], True)
        self.assertNotIn("gmIncludeBusyDetails", captured_data[0])

    def test_returns_error_dict_on_node_failure(self) -> None:
        from app.services.workflow_executor import NodeResult

        http_id = "http-1"
        nodes = {http_id: {"type": "http", "data": {"label": "Fetch", "agentProvidedFields": []}}}
        ex = self._make_executor_with_execute(nodes, [])

        def fake_execute_node(node_id: str, inputs: dict, **kwargs) -> NodeResult:
            return NodeResult(
                node_id=node_id,
                node_label="Fetch",
                node_type="http",
                status="error",
                output={},
                execution_time_ms=5.0,
                error="Connection refused",
            )

        ex.execute_node = fake_execute_node  # type: ignore[assignment]

        tool_def = {"_source": "node_tool", "_node_id": http_id}
        result = ex._execute_node_tool(tool_def, {})

        self.assertIn("error", result)
        self.assertEqual(result["error"], "Connection refused")

    def test_returns_error_when_node_not_found(self) -> None:
        ex = _make_executor({}, [])
        tool_def = {"_source": "node_tool", "_node_id": "ghost"}
        result = ex._execute_node_tool(tool_def, {})
        self.assertIn("error", result)

    def test_preserves_agent_argument_types_when_merging_node_data(self) -> None:
        from app.services.workflow_executor import NodeResult

        node_id = "s3-1"
        ex = self._make_executor_with_execute(
            {
                node_id: {
                    "type": "s3",
                    "data": {
                        "label": "Archive",
                        "agentProvidedFields": ["s3MaxKeys", "s3IncludeBinary"],
                    },
                }
            },
            [],
        )
        captured_data: list[dict] = []

        def fake_execute_node(executed_node_id: str, inputs: dict, **kwargs) -> NodeResult:
            captured_data.append(dict(ex.nodes[executed_node_id]["data"]))
            return NodeResult(
                node_id=executed_node_id,
                node_label="Archive",
                node_type="s3",
                status="success",
                output={},
                execution_time_ms=1.0,
            )

        ex.execute_node = fake_execute_node  # type: ignore[assignment]
        ex._execute_node_tool(
            {"_source": "node_tool", "_node_id": node_id},
            {"s3MaxKeys": 25, "s3IncludeBinary": False},
        )

        self.assertEqual(captured_data[0]["s3MaxKeys"], 25)
        self.assertIs(captured_data[0]["s3IncludeBinary"], False)

    def test_restores_original_data_on_exception(self) -> None:
        http_id = "http-1"
        original_curl = "curl https://original.com"
        nodes = {
            http_id: {
                "type": "http",
                "data": {
                    "label": "Fetch",
                    "curl": original_curl,
                    "agentProvidedFields": ["curl"],
                },
            }
        }
        ex = self._make_executor_with_execute(nodes, [])

        def boom(node_id: str, inputs: dict, **kwargs):  # type: ignore[misc]
            raise RuntimeError("simulated crash")

        ex.execute_node = boom  # type: ignore[assignment]

        tool_def = {"_source": "node_tool", "_node_id": http_id}
        with self.assertRaises(RuntimeError):
            ex._execute_node_tool(tool_def, {"curl": "curl https://other.com"})

        self.assertEqual(ex.nodes[http_id]["data"]["curl"], original_curl)


class TestAgentProvidedBooleanValues(unittest.TestCase):
    def test_coerces_agent_provided_boolean_strings(self) -> None:
        self.assertTrue(_coerce_boolean("true"))
        self.assertFalse(_coerce_boolean("false", default=True))
        self.assertTrue(_coerce_boolean("1"))
        self.assertFalse(_coerce_boolean("0", default=True))


class TestAgentNodeToolIntegration(unittest.TestCase):
    def _make_full_executor(self, nodes: dict, edges: list) -> WorkflowExecutor:
        """WorkflowExecutor stub with all attributes needed by _execute_agent_node."""
        import uuid

        ex = WorkflowExecutor.__new__(WorkflowExecutor)
        ex.nodes = nodes
        ex.edges = edges
        ex.node_results = {}
        ex.agent_progress_queue = None
        ex._sub_agent_call_depth = 0
        ex.check_cancelled = MagicMock()
        ex.hitl_resume_context = {}
        ex.revisions = {}
        ex.conversation_history = None
        ex.workflow_cache = {}
        ex.trace_user_id = None
        ex.actor_user_id = uuid.uuid4()
        ex.workflow_id = uuid.uuid4()
        ex.cancel_event = None
        ex._resolve_template = MagicMock(side_effect=lambda tmpl, *a, **kw: tmpl)
        ex.resolve_expression = MagicMock(return_value="")
        ex._list_mcp_tools = MagicMock(return_value=[])
        ex._build_hitl_mcp_policy = MagicMock(return_value={})
        ex._build_agent_tool_executor = MagicMock(return_value=None)
        return ex

    def test_node_tools_added_to_merged_tools(self) -> None:
        """Node tool schemas appear in the agent's tool list sent to LLM."""
        from unittest.mock import patch

        agent_id = "agent-1"
        http_id = "http-1"
        nodes = {
            agent_id: {
                "type": "agent",
                "data": {
                    "label": "Agent",
                    "model": "claude-3-5-sonnet-20241022",
                    "credentialId": "cred-1",
                    "tools": [],
                    "mcpConnections": [],
                    "skills": [],
                    "toolTimeoutSeconds": 30,
                    "maxToolIterations": 5,
                    "systemInstruction": "You are helpful.",
                    "userMessage": "hello",
                    "active": True,
                },
            },
            http_id: {
                "type": "http",
                "data": {
                    "label": "Fetch Users",
                    "curl": "curl https://api.example.com/users",
                    "agentProvidedFields": ["curl"],
                    "active": True,
                },
            },
        }
        edges = [{"source": http_id, "target": agent_id, "targetHandle": "tool-input"}]

        ex = self._make_full_executor(nodes, edges)

        captured_tools: list[list[dict]] = []

        def fake_execute_llm_with_tools(**kwargs):  # type: ignore[misc]
            captured_tools.append(kwargs.get("tools", []))

            async def _coro() -> dict:
                return {
                    "text": "done",
                    "model": "claude-3-5-sonnet-20241022",
                    "tool_calls": [],
                    "usage": {},
                    "elapsed_ms": 10.0,
                }

            return _coro()

        mock_cred = MagicMock()
        mock_cred.type = MagicMock()
        mock_cred.type.value = "anthropic"
        mock_cred.encrypted_config = b"enc"

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_cred
        mock_db.__enter__ = MagicMock(return_value=mock_db)
        mock_db.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.services.llm_service.execute_llm_with_tools", fake_execute_llm_with_tools),
            patch("app.db.session.SessionLocal", return_value=mock_db),
            patch(
                "app.services.encryption.decrypt_config",
                return_value={"api_key": "test-key"},
            ),
            patch(
                "app.services.agent_memory_service.augment_system_instruction_with_memory",
                side_effect=lambda si, *a, **kw: si,
            ),
        ):
            ex._execute_agent_node(agent_id, {}, nodes[agent_id]["data"])

        tool_names = [t["name"] for t in captured_tools[0]] if captured_tools else []
        self.assertIn("fetch_users", tool_names)
        node_tool = next(t for t in captured_tools[0] if t["name"] == "fetch_users")
        self.assertEqual(node_tool["_source"], "node_tool")
        self.assertIn("curl", node_tool["parameters"]["properties"])

    def test_skill_tool_definitions_carry_drive_access_only_when_enabled(self) -> None:
        """Skill tool metadata exposes Drive files only for opted-in skills."""
        import uuid
        from unittest.mock import patch

        actor_user_id = uuid.uuid4()
        agent_id = "agent-1"
        nodes = {
            agent_id: {
                "type": "agent",
                "data": {
                    "label": "Agent",
                    "model": "claude-3-5-sonnet-20241022",
                    "credentialId": "cred-1",
                    "tools": [],
                    "mcpConnections": [],
                    "skills": [
                        {
                            "id": "drive-skill",
                            "name": "Drive Skill",
                            "content": "---\nname: drive-skill\n---",
                            "files": [{"path": "main.py", "content": "print('ok')"}],
                            "driveFilesEnabled": True,
                        },
                        {
                            "id": "plain-skill",
                            "name": "Plain Skill",
                            "content": "---\nname: plain-skill\n---",
                            "files": [{"path": "main.py", "content": "print('ok')"}],
                            "driveFilesEnabled": False,
                        },
                    ],
                    "toolTimeoutSeconds": 30,
                    "maxToolIterations": 5,
                    "systemInstruction": "You are helpful.",
                    "userMessage": "hello",
                    "active": True,
                },
            },
        }
        ex = self._make_full_executor(nodes, [])
        ex.actor_user_id = actor_user_id

        captured_tools: list[list[dict]] = []
        captured_system_instructions: list[str] = []

        def fake_execute_llm_with_tools(**kwargs):  # type: ignore[misc]
            captured_tools.append(kwargs.get("tools", []))
            captured_system_instructions.append(kwargs.get("system_instruction", ""))

            async def _coro() -> dict:
                return {
                    "text": "done",
                    "model": "claude-3-5-sonnet-20241022",
                    "tool_calls": [],
                    "usage": {},
                    "elapsed_ms": 10.0,
                }

            return _coro()

        mock_cred = MagicMock()
        mock_cred.type = MagicMock()
        mock_cred.type.value = "anthropic"
        mock_cred.encrypted_config = b"enc"

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_cred
        mock_db.__enter__ = MagicMock(return_value=mock_db)
        mock_db.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.services.llm_service.execute_llm_with_tools", fake_execute_llm_with_tools),
            patch("app.db.session.SessionLocal", return_value=mock_db),
            patch(
                "app.services.encryption.decrypt_config",
                return_value={"api_key": "test-key"},
            ),
            patch(
                "app.services.agent_memory_service.augment_system_instruction_with_memory",
                side_effect=lambda si, *a, **kw: si,
            ),
        ):
            ex._execute_agent_node(agent_id, {}, nodes[agent_id]["data"])

        drive_tool = next(t for t in captured_tools[0] if t["name"] == "skill_drive_skill")
        plain_tool = next(t for t in captured_tools[0] if t["name"] == "skill_plain_skill")
        self.assertIs(drive_tool["_drive_files_enabled"], True)
        self.assertEqual(drive_tool["_actor_user_id"], str(actor_user_id))
        self.assertIs(plain_tool["_drive_files_enabled"], False)
        self.assertIn("Drive files are enabled for this skill", captured_system_instructions[0])
        # The agent may run any of the skill's scripts, by path, with arguments.
        parameters = json.loads(drive_tool["parameters"])
        self.assertEqual(set(parameters["properties"]), {"input", "script", "args"})
        self.assertIn("main.py", parameters["properties"]["script"]["enum"])
        self.assertIn("no shell", drive_tool["description"])
        # Each skill keeps one workspace for the run, closed when the agent node ends.
        workspace = drive_tool["_skill_workspace"]
        self.assertIsNotNone(workspace)
        self.assertIsNot(workspace, plain_tool["_skill_workspace"])
        self.assertTrue(workspace.closed)


class TestHitlSingleReviewPolicy(unittest.TestCase):
    """A HITL "ask only once / never ask again" policy must not re-pause after approval."""

    def _make_executor(self) -> WorkflowExecutor:
        ex = WorkflowExecutor.__new__(WorkflowExecutor)
        ex.nodes = {}
        ex.edges = []
        ex.node_results = {}
        ex.actor_user_id = None
        ex.hitl_resume_context = {}
        ex.revisions = {}
        return ex

    def test_policy_detection_single_review(self) -> None:
        ex = self._make_executor()
        single = (
            "First prepare the post but before posting the final prepared tweet, ask only "
            "once for approval then continue and never ask again."
        )
        multi = (
            "Ask for human review before deleting records and before sending emails. "
            "Different critical steps each need their own approval."
        )
        self.assertTrue(ex._hitl_policy_limits_to_single_review(single))
        self.assertTrue(ex._hitl_policy_limits_to_single_review("Always ask only once using HITL."))
        self.assertFalse(ex._hitl_policy_limits_to_single_review(multi))
        self.assertFalse(ex._hitl_policy_limits_to_single_review(""))
        # "once per step" is a per-tool/per-step scope, not a whole-run single review.
        self.assertFalse(
            ex._hitl_policy_limits_to_single_review(
                "For each step, ask once per step for approval."
            )
        )

    def test_executor_suppresses_second_review_after_first_approval(self) -> None:
        from app.services.llm_service import HumanReviewPause

        ex = self._make_executor()
        tool_def = {"name": "request_human_review", "_source": "hitl"}
        args = {
            "review_markdown": "## Proposed Tweet\nAnother distinct tweet",
            "reason": "Tweet proposal for multi-agent orchestration feature",
        }

        # Prior approval already happened AND policy is single-review -> do not pause again.
        suppressed_executor = ex._build_agent_tool_executor(
            node_id="n3",
            hitl_fallback_summary="agent requires review.",
            hitl_mcp_policy=None,
            hitl_suppress_after_first_review=True,
        )
        result = suppressed_executor(tool_def, "request_human_review", args, 30.0)
        self.assertNotIsInstance(result, HumanReviewPause)
        self.assertIsInstance(result, dict)
        self.assertEqual(result.get("status"), "not_required")

        # Without a satisfied single-review policy, the tool still pauses for review.
        normal_executor = ex._build_agent_tool_executor(
            node_id="n3",
            hitl_fallback_summary="agent requires review.",
            hitl_mcp_policy=None,
            hitl_suppress_after_first_review=False,
        )
        pause = normal_executor(tool_def, "request_human_review", args, 30.0)
        self.assertIsInstance(pause, HumanReviewPause)
