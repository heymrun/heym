"""A workflow made in a team's conversation starts shared with that team, to run and edit."""

import copy
import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import ai_assistant, chat_build, chats
from app.config import settings
from app.db.models import (
    Credential,
    CredentialType,
    DashboardConversation,
    DashboardMessage,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowTeamShare,
)
from app.services.chat_build_mode import BuildRequest
from app.services.credential_catalog import CredentialPromptMode
from app.services.encryption import encrypt_config
from app.services.workflow_access import get_workflow_permission

DSL = {
    "name": "Lead intake",
    "description": "Saves website leads",
    "nodes": [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "start", "inputFields": [{"key": "text"}]},
        },
        {
            "id": "done",
            "type": "output",
            "position": {"x": 300, "y": 0},
            "data": {"label": "result", "message": "$start.text"},
        },
    ],
    "edges": [{"id": "e1", "source": "start", "target": "done"}],
}


def _reply(content: str | None, tool: tuple[str, dict] | None = None) -> MagicMock:
    calls = None
    if tool is not None:
        call = MagicMock(id="call-1")
        call.function.name = tool[0]
        call.function.arguments = json.dumps(tool[1])
        calls = [call]
    usage = MagicMock(prompt_tokens=10, completion_tokens=2, total_tokens=12)
    message = MagicMock(content=content, tool_calls=calls)
    return MagicMock(choices=[MagicMock(message=message)], usage=usage)


class TeamWorkflowShareTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.maker, self.teammate, self.outsider = (
            User(email=f"{name}-{uuid.uuid4()}@example.com", hashed_password="x", name=name)
            for name in ("Maker", "Teammate", "Outsider")
        )
        self.users = (self.maker, self.teammate, self.outsider)
        self.db.add_all(self.users)
        await self.db.flush()
        self.team = Team(name="Sales", creator_id=self.teammate.id)
        self.db.add(self.team)
        await self.db.flush()
        self.db.add_all(
            TeamMember(team_id=self.team.id, user_id=user.id)
            for user in (self.maker, self.teammate)
        )
        await self.db.commit()
        announce = patch.object(chat_build, "announce_workflow_saved", AsyncMock())
        announce.start()
        self.addCleanup(announce.stop)

    async def asyncTearDown(self) -> None:
        ids = [user.id for user in self.users]
        await self.db.rollback()
        await self.db.execute(delete(Workflow).where(Workflow.owner_id.in_(ids)))
        await self.db.execute(
            delete(DashboardConversation).where(DashboardConversation.user_id.in_(ids))
        )
        await self.db.execute(delete(Credential).where(Credential.owner_id.in_(ids)))
        await self.db.delete(self.team)
        for user in self.users:
            await self.db.delete(user)
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()

    def _session(self, user: User, team_id: uuid.UUID | None) -> chat_build.ChatBuildSession:
        return chat_build.ChatBuildSession(
            db=self.db,
            user=user,
            request=BuildRequest(),
            selected_credential=SimpleNamespace(id=uuid.uuid4(), owner_id=user.id, type="openai"),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id="conv-1",
            team_id=team_id,
        )

    async def _shares(self, workflow_id: str) -> list[tuple[uuid.UUID, str]]:
        rows = await self.db.execute(
            select(WorkflowTeamShare.team_id, WorkflowTeamShare.permission).where(
                WorkflowTeamShare.workflow_id == uuid.UUID(workflow_id)
            )
        )
        return [(row.team_id, row.permission) for row in rows]

    async def _save(self, session: chat_build.ChatBuildSession, dsl: dict = DSL) -> dict:
        outcome = await session.call("save_workflow", {"workflow": copy.deepcopy(dsl)})
        return json.loads(outcome.result)

    async def test_the_conversations_team_can_run_and_edit_it(self) -> None:
        result = await self._save(self._session(self.maker, self.team.id))

        self.assertEqual(result["status"], "created")
        self.assertEqual(await self._shares(result["workflow_id"]), [(self.team.id, "write")])
        self.assertEqual(result["shared_with_team"]["name"], "Sales")
        self.assertEqual(result["shared_with_team"]["permission"], "write")
        workflow = await self.db.get(Workflow, uuid.UUID(result["workflow_id"]))
        self.assertEqual(
            await get_workflow_permission(self.db, workflow, self.teammate.id, is_admin=False),
            "write",
        )
        self.assertIsNone(
            await get_workflow_permission(self.db, workflow, self.outsider.id, is_admin=False)
        )

    async def test_the_share_is_in_the_audit_log(self) -> None:
        with patch("app.api.chat_team_share.audit") as audit:
            result = await self._save(self._session(self.maker, self.team.id))

        entry = audit.call_args.kwargs
        self.assertEqual(entry["action"], "workflow.team_share_add")
        self.assertEqual(str(entry["target_id"]), result["workflow_id"])
        self.assertEqual(entry["team_id"], self.team.id)
        self.assertEqual(entry["permission"], "write")

    async def test_only_the_team_can_change_it_in_a_later_message(self) -> None:
        created = await self._save(self._session(self.maker, self.team.id))
        change = {
            "workflow": {**copy.deepcopy(DSL), "description": "Saves every lead"},
            "workflow_id": created["workflow_id"],
        }

        refused = await self._session(self.outsider, self.team.id).call("save_workflow", change)
        self.assertNotEqual(json.loads(refused.result).get("status"), "saved")
        saved = await self._session(self.teammate, self.team.id).call("save_workflow", change)
        self.assertEqual(json.loads(saved.result)["status"], "saved")

        workflow = await self.db.get(Workflow, uuid.UUID(created["workflow_id"]))
        self.assertEqual(workflow.description, "Saves every lead")
        self.assertEqual(workflow.owner_id, self.maker.id)

    async def test_a_later_save_keeps_the_read_access_its_owner_chose(self) -> None:
        session = self._session(self.maker, self.team.id)
        created = await self._save(session)
        await self.db.execute(
            update(WorkflowTeamShare)
            .where(WorkflowTeamShare.workflow_id == uuid.UUID(created["workflow_id"]))
            .values(permission="read")
        )
        await self.db.commit()

        saved = await self._save(session, {**DSL, "description": "Saves every lead"})

        self.assertEqual(saved["status"], "saved")
        self.assertEqual(await self._shares(created["workflow_id"]), [(self.team.id, "read")])

    async def test_a_later_save_leaves_the_sharing_to_the_owner(self) -> None:
        session = self._session(self.maker, self.team.id)
        created = await self._save(session)
        await self.db.execute(
            delete(WorkflowTeamShare).where(
                WorkflowTeamShare.workflow_id == uuid.UUID(created["workflow_id"])
            )
        )
        await self.db.commit()

        saved = await self._save(session, {**DSL, "description": "Saves every lead"})

        self.assertEqual(saved["status"], "saved")
        self.assertEqual(saved["workflow_id"], created["workflow_id"])
        self.assertNotIn("shared_with_team", saved)
        self.assertEqual(await self._shares(created["workflow_id"]), [])

    async def test_a_workflow_from_before_the_conversation_stays_private(self) -> None:
        own = Workflow(
            name="Private notes", description="", owner_id=self.maker.id, nodes=[], edges=[]
        )
        self.db.add(own)
        await self.db.commit()

        outcome = await self._session(self.maker, self.team.id).call(
            "save_workflow", {"workflow": copy.deepcopy(DSL), "workflow_id": str(own.id)}
        )

        self.assertEqual(json.loads(outcome.result)["status"], "saved")
        self.assertEqual(await self._shares(str(own.id)), [])

    async def test_a_personal_chat_shares_nothing(self) -> None:
        result = await self._save(self._session(self.maker, None))
        self.assertEqual(await self._shares(result["workflow_id"]), [])
        self.assertNotIn("shared_with_team", result)

    async def test_someone_not_on_the_team_shares_nothing_with_it(self) -> None:
        result = await self._save(self._session(self.outsider, self.team.id))
        self.assertEqual(result["status"], "created")
        self.assertEqual(await self._shares(result["workflow_id"]), [])

    async def test_a_workflow_made_for_a_skill_is_shared_too(self) -> None:
        session = self._session(self.maker, self.team.id)
        outcome = await session._persist_skill(
            None, "Lead scoring", copy.deepcopy(DSL["nodes"]), copy.deepcopy(DSL["edges"])
        )
        result = json.loads(outcome.result)
        self.assertEqual(await self._shares(result["workflow_id"]), [(self.team.id, "write")])
        self.assertEqual(result["shared_with_team"]["name"], "Sales")

    async def test_a_turn_without_build_mode_shares_what_the_builder_makes(self) -> None:
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=json.dumps(DSL)))]
        client = MagicMock()
        client.chat.completions.create.return_value = response
        raw = await ai_assistant.create_and_run_generated_workflow_tool(
            db=self.db,
            user=self.maker,
            client=client,
            model="gpt-4o-mini",
            selected_credential=SimpleNamespace(
                id=uuid.uuid4(), owner_id=self.maker.id, type="openai"
            ),
            selected_model="gpt-4o-mini",
            goal="Save website leads",
            inputs={},
            available_workflows=[],
            public_base_url="http://localhost",
            team_id=self.team.id,
        )
        result = json.loads(raw)
        self.assertEqual(result["status"], "created")
        self.assertEqual(await self._shares(result["workflow_id"]), [(self.team.id, "write")])
        self.assertEqual(result["shared_with_team"]["name"], "Sales")

    async def _message(self, build: BuildRequest | None, replies: list[MagicMock]) -> Workflow:
        """Run one message of the team's conversation as the maker; the workflow it left."""
        conversation = DashboardConversation(
            user_id=self.teammate.id, title="Sales", source="space", team_id=self.team.id
        )
        credential = Credential(
            owner_id=self.maker.id,
            name="OpenAI",
            type=CredentialType.openai,
            encrypted_config=encrypt_config({"api_key": "sk-test"}),
        )
        self.db.add_all([conversation, credential])
        await self.db.flush()
        self.db.add(
            DashboardMessage(
                conversation_id=conversation.id,
                role="user",
                content="Build a lead intake workflow",
                author_user_id=self.maker.id,
            )
        )
        await self.db.commit()
        client = MagicMock()
        client.chat.completions.create.side_effect = replies
        turn = chats.ChatTurn(
            content="Build a lead intake workflow",
            credential_id=credential.id,
            model="gpt-4o-mini",
            attachments=[],
            build=build,
        )
        with (
            patch.object(
                chats,
                "async_session_maker",
                async_sessionmaker(self.engine, expire_on_commit=False),
            ),
            patch.object(
                chats,
                "resolve_model_binding",
                side_effect=lambda *_a, **kw: (
                    client,
                    "OpenAI",
                    "gpt-4o-mini",
                    kw["trace_context"],
                ),
            ),
            patch.object(chats, "ChatWorkTools", MagicMock(load=AsyncMock(return_value=None))),
            patch.object(chats.registry, "publish", AsyncMock()),
            patch.object(ai_assistant, "record_llm_trace"),
            patch.object(ai_assistant, "record_run_history"),
        ):
            await chats._run_chat_turn(
                str(conversation.id), self.maker.id, turn, "http://localhost"
            )
        rows = await self.db.execute(select(Workflow).where(Workflow.owner_id == self.maker.id))
        return rows.scalar_one()

    async def test_an_editors_message_leaves_a_shared_workflow(self) -> None:
        workflow = await self._message(
            BuildRequest(),
            [_reply(None, ("save_workflow", {"workflow": DSL})), _reply("Built it.")],
        )
        self.assertEqual(await self._shares(str(workflow.id)), [(self.team.id, "write")])

    async def test_a_viewers_message_leaves_a_shared_workflow(self) -> None:
        workflow = await self._message(
            None,
            [
                _reply(None, ("create_workflow", {"goal": "Save website leads"})),
                _reply(json.dumps(DSL)),
                _reply("Built it."),
            ],
        )
        self.assertEqual(await self._shares(str(workflow.id)), [(self.team.id, "write")])
