"""patch_workflow: editing parts of a saved workflow from Chat, Spaces and MCP."""

import copy
import json
import unittest
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chat_build
from app.db.models import CredentialType, Workflow, WorkflowVersion
from app.services.chat_build_mode import BuildRequest, build_mode_instructions
from app.services.credential_catalog import CatalogCredential, CredentialPromptMode

LONG_PROMPT = "\n".join(f"Rule {number}: answer politely." for number in range(1500))


def _nodes(credential_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "start", "inputFields": [{"key": "text"}]},
        },
        {
            "id": "writer",
            "type": "agent",
            "position": {"x": 300, "y": 0},
            "data": {
                "label": "writer",
                "credentialId": credential_id,
                "model": "gpt-5",
                "systemInstruction": LONG_PROMPT,
            },
        },
        {
            "id": "done",
            "type": "output",
            "position": {"x": 600, "y": 0},
            "data": {"label": "result", "message": "$writer.text"},
        },
    ]


EDGES = [
    {"id": "e1", "source": "start", "target": "writer"},
    {"id": "e2", "source": "writer", "target": "done"},
]


class PatchWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.user = SimpleNamespace(id=uuid.uuid4(), email="owner@example.com", user_rules=None)
        self.db = MagicMock()
        self.db.commit = AsyncMock()
        self.db.refresh = AsyncMock()
        self.db.execute = AsyncMock(return_value=MagicMock(scalar=MagicMock(return_value=2)))
        # The owner's credential, which this collaborator cannot read.
        self.owner_credential = str(uuid.uuid4())
        self.target = Workflow(
            id=uuid.uuid4(),
            owner_id=self.user.id,
            name="Lead replies",
            description="Drafts a reply",
            nodes=_nodes(self.owner_credential),
            edges=copy.deepcopy(EDGES),
        )
        self.writable = True
        self.catalog: list[CatalogCredential] = []
        self.audit = MagicMock()
        self.stack = ExitStack()
        for name, value in {
            "get_workflow_for_user": AsyncMock(side_effect=self._get_workflow),
            "user_can_write_workflow": AsyncMock(side_effect=lambda *_: self.writable),
            "load_credential_catalog": AsyncMock(side_effect=lambda *_: self.catalog),
            "load_accessible_credential_ids": AsyncMock(
                side_effect=lambda *_: {str(c.id) for c in self.catalog}
            ),
            "load_data_table_catalog": AsyncMock(return_value=[]),
            "audit": self.audit,
            "announce_workflow_saved": AsyncMock(),
            "queue_collab_saved": AsyncMock(),
        }.items():
            self.stack.enter_context(patch.object(chat_build, name, value))

    def tearDown(self) -> None:
        self.stack.close()

    async def _get_workflow(self, _db: Any, workflow_id: uuid.UUID, _user: uuid.UUID) -> Any:
        return self.target if self.target.id == workflow_id else None

    def _session(self, target: uuid.UUID | None = None) -> chat_build.ChatBuildSession:
        return chat_build.ChatBuildSession(
            db=self.db,
            user=self.user,
            request=BuildRequest(target_workflow_id=target),
            selected_credential=SimpleNamespace(
                id=uuid.uuid4(), owner_id=self.user.id, type="openai"
            ),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id="conv-1",
        )

    async def _patch(self, *changes: dict[str, Any], **args: Any) -> Any:
        session = self._session(args.pop("target", self.target.id))
        return await session.call("patch_workflow", {"changes": list(changes), **args})

    async def test_one_line_of_a_long_prompt_changes_and_the_rest_stays(self) -> None:
        before = copy.deepcopy(self.target.nodes)

        outcome = await self._patch(
            {
                "op": "replace_text",
                "id": "writer",
                "field": "systemInstruction",
                "old_text": "Rule 700: answer politely.",
                "new_text": "Rule 700: answer in Turkish.",
            }
        )

        prompt = self.target.nodes[1]["data"]["systemInstruction"]
        self.assertIn("Rule 700: answer in Turkish.", prompt)
        self.assertEqual(len(prompt.splitlines()), 1500)
        self.assertEqual(self.target.nodes[0], before[0])
        self.assertEqual(self.target.nodes[2], before[2])
        self.assertEqual(self.target.edges, EDGES)
        self.assertEqual(self.target.name, "Lead replies")
        self.assertIn("1 change · version 4", outcome.summary)

    async def test_the_result_does_not_repeat_the_workflow_to_the_model(self) -> None:
        outcome = await self._patch({"op": "update_node", "id": "done", "set": {"message": "$x"}})

        result = json.loads(outcome.result)
        self.assertLess(len(outcome.result), 1000)
        self.assertEqual(result["status"], "saved")
        self.assertEqual(result["applied"], ["Updated result: message"])
        # The chat's workflow card still gets the graph.
        self.assertEqual(len(outcome.events[0]["nodes"]), 3)

    async def test_an_edited_node_keeps_a_credential_the_editor_cannot_read(self) -> None:
        await self._patch({"op": "update_node", "id": "writer", "set": {"label": "drafter"}})

        self.assertEqual(self.target.nodes[1]["data"]["credentialId"], self.owner_credential)
        self.assertEqual(self.target.nodes[1]["data"]["model"], "gpt-5")

    async def test_a_foreign_credential_id_does_not_reach_a_node(self) -> None:
        await self._patch(
            {"op": "update_node", "id": "writer", "set": {"credentialId": str(uuid.uuid4())}}
        )

        self.assertEqual(self.target.nodes[1]["data"]["credentialId"], self.owner_credential)

    async def test_an_added_node_asks_for_its_credential_before_anything_is_saved(self) -> None:
        self.catalog = [
            CatalogCredential(uuid.uuid4(), "team-slack", CredentialType.slack, shared=False),
            CatalogCredential(uuid.uuid4(), "sales-slack", CredentialType.slack, shared=False),
        ]

        outcome = await self._patch(
            {
                "op": "add_node",
                "node": {"id": "tell", "type": "slack", "data": {"label": "tell", "message": "x"}},
            }
        )

        self.assertEqual(outcome.status, "pending")
        self.assertEqual(json.loads(outcome.result)["status"], "requires_credentials")
        self.assertEqual(len(self.target.nodes), 3)
        self.db.commit.assert_not_awaited()

    async def test_the_replaced_graph_becomes_a_version_and_is_audited(self) -> None:
        await self._patch({"op": "remove_node", "id": "done"})

        version = self.db.add.call_args.args[0]
        self.assertIsInstance(version, WorkflowVersion)
        self.assertEqual(len(version.nodes), 3)
        self.assertEqual(self.audit.call_args.kwargs["action"], "workflow.update")

    async def test_a_change_that_does_not_fit_saves_nothing(self) -> None:
        before = copy.deepcopy(self.target.nodes)

        outcome = await self._patch(
            {"op": "update_node", "id": "done", "set": {"message": "$x"}},
            {"op": "remove_node", "id": "ghost"},
        )

        self.assertEqual(outcome.status, "error")
        self.assertIn("Nothing was changed. Change 2", outcome.result)
        self.assertEqual(self.target.nodes, before)
        self.db.commit.assert_not_awaited()

    async def test_a_read_only_workflow_is_refused(self) -> None:
        self.writable = False

        outcome = await self._patch({"op": "remove_node", "id": "done"})

        self.assertIn("read-only", outcome.result)
        self.db.commit.assert_not_awaited()

    async def test_without_a_target_the_workflow_is_named(self) -> None:
        change = {"op": "update_node", "id": "done", "set": {"message": "$x"}}

        nameless = await self._patch(change, target=None)
        named = await self._patch(change, target=None, workflow_id=str(self.target.id))

        self.assertIn("workflow_id", nameless.result)
        self.assertEqual(named.status, "success")
        self.assertEqual(self.target.nodes[2]["data"]["message"], "$x")

    async def test_a_patch_after_a_passing_run_needs_a_new_run(self) -> None:
        session = self._session(self.target.id)
        session.progress.record_save(self.target.id)
        session.progress.record_run("success")

        await session.call(
            "patch_workflow",
            {"changes": [{"op": "update_node", "id": "done", "set": {"message": "$x"}}]},
        )

        self.assertEqual((await session.call("finish", {"summary": "Done"})).status, "error")

    async def test_a_patch_leaves_the_title_of_a_widget_alone(self) -> None:
        self.target.kind = "dashboard_widget"
        self.target.nodes = [
            {"id": "rows", "type": "set", "position": {}, "data": {"label": "rows"}},
            {"id": "chart", "type": "chartOutput", "position": {}, "data": {"label": "chart"}},
        ]
        sync = AsyncMock()

        with patch.object(chat_build, "sync_dashboard_widget", sync):
            await self._patch({"op": "update_node", "id": "chart", "set": {"chartType": "bar"}})

        sync.assert_awaited_once_with(
            self.db, self.target, renamed=False, described=False, graph_changed=True
        )

    def test_the_step_row_names_the_changes_without_their_text(self) -> None:
        shown = self._session().display_args(
            "patch_workflow",
            {
                "changes": [
                    {"op": "update_node", "id": "done", "set": {"message": "secret text"}},
                    {"op": "replace_text", "id": "writer", "field": "code", "old_text": "a"},
                ]
            },
        )

        self.assertEqual(
            shown["changes"],
            [
                {"op": "update_node", "id": "done", "fields": ["message"]},
                {"op": "replace_text", "id": "writer", "fields": ["code"]},
            ],
        )

    def test_the_instructions_send_edits_to_the_patch_tool(self) -> None:
        text = build_mode_instructions("Lead replies", self.target.id)

        self.assertIn("- patch_workflow:", text)
        self.assertIn("node_ids", text)
        self.assertNotIn("save the complete workflow again", text)
