"""The Decision node uses only decision credentials the run's user can reach.

A node stores its credential by id, and a workflow shared with someone shows them that
id. Every other node resolves the id through the run user's access (owner, direct share
or team share). The Decision node read the row by id alone, so pasting another user's
id into one's own workflow spent that user's key. These tests run real workflows
against PostgreSQL and check who can and cannot reach the provider.

Requires a reachable PostgreSQL instance with migrations applied, like the other
real-database tests (see AGENTS.md, "PostgreSQL Integration Tests").
"""

import unittest
import uuid
from unittest import mock

from sqlalchemy import delete, text

from app.db.models import (
    Credential,
    CredentialShare,
    CredentialTeamShare,
    CredentialType,
    Team,
    TeamMember,
    User,
)
from app.db.session import SessionLocal
from app.services.decision_models import load_decision_credential
from app.services.encryption import encrypt_config
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import decision_node
from app.services.workflow_executor import execute_workflow

OWNER_KEY = "owner-decision-key-0123456789"
PROVIDER_RESPONSE = {"model": "jev-latest", "answers": {"q": {"type": "noul", "noul": 0.9}}}


def _is_db_reachable() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


class DecisionNodeLooksUpAsTheRunUserTests(unittest.TestCase):
    def test_the_node_passes_the_executors_access_lookup(self) -> None:
        executor = mock.Mock()
        executor._build_llm_trace_context.return_value = None
        node_data = {
            "label": "decide",
            "credentialId": str(uuid.uuid4()),
            "model": "jev-latest",
            "state": "plain text",
            "questions": [{"id": "q", "type": "noul", "instructions": "Urgent?"}],
        }
        ctx = NodeExecutionContext(
            executor=executor,
            node_id="decide",
            inputs={},
            allow_branch_skip=False,
            start_time=0.0,
            node={"id": "decide", "type": "decision", "data": node_data},
            node_type="decision",
            node_data=node_data,
            node_label="decide",
        )
        with (
            mock.patch.object(
                decision_node,
                "load_decision_credential",
                return_value={"base_url": "https://decide.example.com", "api_key": "k"},
            ) as load,
            mock.patch.object(decision_node, "call_decision_model", return_value={}),
        ):
            decision_node.execute(ctx)

        self.assertIs(load.call_args.kwargs["lookup"], executor._get_accessible_credential)


class RealPostgresDecisionCredentialScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        if not _is_db_reachable():
            self.skipTest("PostgreSQL database is not reachable")
        self.owner_id = uuid.uuid4()
        self.other_id = uuid.uuid4()
        self.outsider_id = uuid.uuid4()
        self.team_id = uuid.uuid4()
        self.other_team_id = uuid.uuid4()
        self.credential_id = uuid.uuid4()
        self.other_openai_id = uuid.uuid4()
        with SessionLocal() as db:
            for user_id in (self.owner_id, self.other_id, self.outsider_id):
                db.add(
                    User(
                        id=user_id,
                        email=f"decision-{user_id.hex[:12]}@example.com",
                        hashed_password="x",
                        name="Decision",
                    )
                )
            db.flush()
            db.add(Team(id=self.team_id, name="Decision team", creator_id=self.owner_id))
            db.add(Team(id=self.other_team_id, name="Other team", creator_id=self.owner_id))
            db.add(
                Credential(
                    id=self.credential_id,
                    owner_id=self.owner_id,
                    name=f"decision-{self.credential_id.hex[:8]}",
                    type=CredentialType.decision,
                    encrypted_config=encrypt_config(
                        {"base_url": "https://decide.example.com", "api_key": OWNER_KEY}
                    ),
                )
            )
            db.add(
                Credential(
                    id=self.other_openai_id,
                    owner_id=self.owner_id,
                    name=f"openai-{self.other_openai_id.hex[:8]}",
                    type=CredentialType.openai,
                    encrypted_config=encrypt_config({"api_key": "sk-owner"}),
                )
            )
            db.commit()

    def tearDown(self) -> None:
        with SessionLocal() as db:
            credential_ids = [self.credential_id, self.other_openai_id]
            team_ids = [self.team_id, self.other_team_id]
            db.execute(
                delete(CredentialShare).where(CredentialShare.credential_id.in_(credential_ids))
            )
            db.execute(
                delete(CredentialTeamShare).where(
                    CredentialTeamShare.credential_id.in_(credential_ids)
                )
            )
            db.execute(delete(Credential).where(Credential.id.in_(credential_ids)))
            db.execute(delete(TeamMember).where(TeamMember.team_id.in_(team_ids)))
            db.execute(delete(Team).where(Team.id.in_(team_ids)))
            db.execute(
                delete(User).where(User.id.in_([self.owner_id, self.other_id, self.outsider_id]))
            )
            db.commit()

    def _run(self, actor_user_id: uuid.UUID, credential_id: uuid.UUID) -> tuple[dict, list]:
        nodes = [
            {"id": "start", "type": "textInput", "data": {"label": "start"}},
            {
                "id": "decide",
                "type": "decision",
                "data": {
                    "label": "decide",
                    "credentialId": str(credential_id),
                    "model": "jev-latest",
                    "state": "Payments are failing for every customer.",
                    "questions": [{"id": "q", "type": "noul", "instructions": "Urgent?"}],
                },
            },
        ]
        with mock.patch.object(
            decision_node, "call_decision_model", return_value=dict(PROVIDER_RESPONSE)
        ) as provider:
            result = execute_workflow(
                workflow_id=uuid.uuid4(),
                nodes=nodes,
                edges=[{"id": "e1", "source": "start", "target": "decide"}],
                inputs={},
                actor_user_id=actor_user_id,
            )
        node = next(r for r in result.node_results if r.get("node_id") == "decide")
        return node, provider.call_args_list

    def _assert_refused(self, node: dict, calls: list) -> None:
        self.assertEqual(node["status"], "error")
        self.assertIn("Decision credential not found", str(node.get("error")))
        self.assertEqual(calls, [])

    def _assert_ran_with_owner_key(self, node: dict, calls: list) -> None:
        self.assertEqual(node["status"], "success", node.get("error"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["api_key"], OWNER_KEY)

    def _share_with_team_and_add(self, member_of: uuid.UUID, user_id: uuid.UUID) -> None:
        """Share the credential with ``self.team_id`` and put the user in ``member_of``."""
        with SessionLocal() as db:
            db.add(TeamMember(id=uuid.uuid4(), team_id=member_of, user_id=user_id))
            db.add(
                CredentialTeamShare(
                    id=uuid.uuid4(), credential_id=self.credential_id, team_id=self.team_id
                )
            )
            db.commit()

    def test_another_users_private_credential_is_refused(self) -> None:
        self._assert_refused(*self._run(self.other_id, self.credential_id))

    def test_the_owner_runs_with_their_own_credential(self) -> None:
        self._assert_ran_with_owner_key(*self._run(self.owner_id, self.credential_id))

    def test_a_direct_share_lets_the_recipient_run_it(self) -> None:
        with SessionLocal() as db:
            db.add(
                CredentialShare(
                    id=uuid.uuid4(), credential_id=self.credential_id, user_id=self.other_id
                )
            )
            db.commit()
        self._assert_ran_with_owner_key(*self._run(self.other_id, self.credential_id))

    def test_a_removed_share_is_refused_again(self) -> None:
        with SessionLocal() as db:
            db.add(
                CredentialShare(
                    id=uuid.uuid4(), credential_id=self.credential_id, user_id=self.other_id
                )
            )
            db.commit()
        self._assert_ran_with_owner_key(*self._run(self.other_id, self.credential_id))

        with SessionLocal() as db:
            db.execute(
                delete(CredentialShare).where(
                    CredentialShare.credential_id == self.credential_id,
                    CredentialShare.user_id == self.other_id,
                )
            )
            db.commit()
        self._assert_refused(*self._run(self.other_id, self.credential_id))

    def test_a_team_share_lets_a_member_run_it(self) -> None:
        self._share_with_team_and_add(self.team_id, self.other_id)
        self._assert_ran_with_owner_key(*self._run(self.other_id, self.credential_id))

    def test_a_member_of_another_team_is_refused(self) -> None:
        self._share_with_team_and_add(self.other_team_id, self.outsider_id)
        self._assert_refused(*self._run(self.outsider_id, self.credential_id))

    def test_another_users_credential_of_a_different_type_reads_as_not_found(self) -> None:
        self._assert_refused(*self._run(self.other_id, self.other_openai_id))

    def test_the_model_router_lookup_still_reads_by_id(self) -> None:
        # A shared router spends its owner's decision credential: access is checked when
        # the router is saved, so the router's own lookup takes no run user.
        loaded = load_decision_credential(str(self.credential_id))
        self.assertEqual(loaded["api_key"], OWNER_KEY)


if __name__ == "__main__":
    unittest.main()
