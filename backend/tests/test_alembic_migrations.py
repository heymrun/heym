"""Tests for the Alembic revision graph."""

import unittest
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


class AlembicMigrationGraphTest(unittest.TestCase):
    def setUp(self) -> None:
        backend_dir = Path(__file__).resolve().parents[1]
        config = Config(backend_dir / "alembic.ini")
        config.set_main_option("script_location", str(backend_dir / "alembic"))
        self.script = ScriptDirectory.from_config(config)

    def test_revision_graph_has_one_head(self) -> None:
        self.assertEqual(self.script.get_heads(), ["179_repair_data_table_surrogates"])

    def test_shared_chat_conversations_follows_agent_mcp_login(self) -> None:
        revision = self.script.get_revision("165_shared_chat_conversations")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "164_agent_mcp_login")

    def test_agent_mcp_login_follows_mcp_api_key_version(self) -> None:
        revision = self.script.get_revision("164_agent_mcp_login")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "163_mcp_api_key_version")

    def test_mcp_api_key_version_follows_run_history_started_by(self) -> None:
        revision = self.script.get_revision("163_mcp_api_key_version")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "162_run_history_started_by")

    def test_run_history_started_by_follows_run_history_encryption(self) -> None:
        revision = self.script.get_revision("162_run_history_started_by")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "161_run_history_encryption")

    def test_board_card_run_actor_follows_vector_store_share_perm(self) -> None:
        revision = self.script.get_revision("160_board_card_run_actor")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "159_vector_store_share_perm")

    def test_vector_store_share_perm_follows_outlook_calendar_credential(self) -> None:
        revision = self.script.get_revision("159_vector_store_share_perm")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "158_outlook_calendar_credential")

    def test_outlook_calendar_credential_follows_outlook_credential(self) -> None:
        revision = self.script.get_revision("158_outlook_calendar_credential")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "157_outlook_credential")

    def test_outlook_credential_follows_gmail_credential(self) -> None:
        revision = self.script.get_revision("157_outlook_credential")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "156_gmail_credential")

    def test_gmail_credential_follows_mcp_server_endpoint_path(self) -> None:
        revision = self.script.get_revision("156_gmail_credential")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "155_mcp_server_endpoint_path")

    def test_mcp_server_endpoint_path_follows_vector_store_ingest_jobs(self) -> None:
        revision = self.script.get_revision("155_mcp_server_endpoint_path")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "154_vector_store_ingest_jobs")

    def test_vector_store_ingest_jobs_follows_account_security(self) -> None:
        revision = self.script.get_revision("154_vector_store_ingest_jobs")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "153_account_security")

    def test_account_security_follows_encryption_key_rotation(self) -> None:
        revision = self.script.get_revision("153_account_security")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "152_encryption_key_rotation")

    def test_encryption_key_rotation_follows_k8s_secret_credentials(self) -> None:
        revision = self.script.get_revision("152_encryption_key_rotation")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "151_k8s_secret_credentials")

    def test_k8s_secret_credentials_follows_google_meet_credential(self) -> None:
        revision = self.script.get_revision("151_k8s_secret_credentials")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "150_google_meet_credential")

    def test_google_meet_credential_follows_board_auto_advance(self) -> None:
        revision = self.script.get_revision("150_google_meet_credential")
        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "149_board_auto_advance")

    def test_board_auto_advance_follows_node_analytics(self) -> None:
        revision = self.script.get_revision("149_board_auto_advance")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "148_node_analytics")

    def test_node_analytics_follows_a2a_agent(self) -> None:
        revision = self.script.get_revision("148_node_analytics")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "147_a2a_agent")

    def test_a2a_agent_follows_runs_per_test(self) -> None:
        revision = self.script.get_revision("147_a2a_agent")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "146_eval_run_runs_per_test")

    def test_runs_per_test_follows_suite_run_heartbeat(self) -> None:
        revision = self.script.get_revision("146_eval_run_runs_per_test")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "145_suite_run_heartbeat")

    def test_suite_run_heartbeat_follows_agent_suites(self) -> None:
        revision = self.script.get_revision("145_suite_run_heartbeat")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "144_add_agent_suites")

    def test_agent_suites_follow_workflow_concurrency(self) -> None:
        revision = self.script.get_revision("144_add_agent_suites")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "143_workflow_concurrency")

    def test_credential_setup_follows_trigger_poll_state(self) -> None:
        revision = self.script.get_revision("141_add_credential_setup")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "140_add_trigger_poll_state")

    def test_trigger_poll_state_follows_slack_bot_credential(self) -> None:
        revision = self.script.get_revision("140_add_trigger_poll_state")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "139_add_slack_bot_credential")

    def test_smtp_from_key_follows_chat_skill_write(self) -> None:
        revision = self.script.get_revision("137_add_smtp_from_key")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "136_add_chat_skill_write")

    def test_chat_skill_write_follows_file_upload_slot_inputs(self) -> None:
        revision = self.script.get_revision("136_add_chat_skill_write")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "135_add_file_upload_slot_inputs")

    def test_file_upload_slot_inputs_follow_dashboard_widget_links(self) -> None:
        revision = self.script.get_revision("135_add_file_upload_slot_inputs")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "134_add_dashboard_widget_links")

    def test_dashboard_widget_links_follow_dashboard_record_pages(self) -> None:
        revision = self.script.get_revision("134_add_dashboard_widget_links")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "133_add_dashboard_record_pages")

    def test_dashboard_record_pages_follow_chat_build_queue_fields(self) -> None:
        revision = self.script.get_revision("133_add_dashboard_record_pages")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "132_add_chat_build_queue_fields")

    def test_chat_build_queue_fields_follow_work_integration(self) -> None:
        revision = self.script.get_revision("132_add_chat_build_queue_fields")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "131_add_work_integration")

    def test_work_integration_revision_follows_cron_cleanup_claims(self) -> None:
        revision = self.script.get_revision("131_add_work_integration")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "130_add_cron_cleanup_claims")

    def test_cron_cleanup_claims_revision_follows_workflow_share_permission(self) -> None:
        revision = self.script.get_revision("130_add_cron_cleanup_claims")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "129_workflow_share_permission")

    def test_workflow_share_permission_follows_explicit_flag(self) -> None:
        revision = self.script.get_revision("129_workflow_share_permission")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "128_workflow_share_explicit_flag")

    def test_workflow_share_explicit_flag_follows_dashboard_shares(self) -> None:
        revision = self.script.get_revision("128_workflow_share_explicit_flag")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "127_add_dashboard_shares")

    def test_dashboard_shares_follow_eval_run_judge_columns(self) -> None:
        revision = self.script.get_revision("127_add_dashboard_shares")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "126_eval_run_judge_cols")

    def test_eval_run_judge_columns_follow_llm_trace_router_columns(self) -> None:
        revision = self.script.get_revision("126_eval_run_judge_cols")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "125_llm_trace_router_cols")

    def test_llm_trace_router_columns_follow_model_router(self) -> None:
        revision = self.script.get_revision("125_llm_trace_router_cols")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "124_add_model_router_cred")

    def test_model_router_revision_follows_decision_credential(self) -> None:
        revision = self.script.get_revision("124_add_model_router_cred")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "123_add_decision_cred_type")

    def test_decision_credential_revision_follows_vector_store_metadata_index(self) -> None:
        revision = self.script.get_revision("123_add_decision_cred_type")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "122_vsi_metadata_index")

    def test_vector_store_metadata_index_follows_running_node_start_times(self) -> None:
        revision = self.script.get_revision("122_vsi_metadata_index")

        self.assertIsNotNone(revision)
        self.assertEqual(revision.down_revision, "121_running_node_start_times")

    def test_folder_icon_revision_follows_oauth_token_hashes(self) -> None:
        folder_icon_revision = self.script.get_revision("112_add_folder_icon")

        self.assertIsNotNone(folder_icon_revision)
        self.assertEqual(folder_icon_revision.down_revision, "111_backfill_oauth_token_hashes")

    def test_folder_description_revision_follows_folder_icon(self) -> None:
        folder_description_revision = self.script.get_revision("113_add_folder_description")

        self.assertIsNotNone(folder_description_revision)
        self.assertEqual(folder_description_revision.down_revision, "112_add_folder_icon")

    def test_capability_secret_revisions_form_one_chain(self) -> None:
        chain = {
            "109_hash_mcp_api_keys": "108_add_alerts",
            "110_hash_portal_sessions": "109_hash_mcp_api_keys",
            "111_backfill_oauth_token_hashes": "110_hash_portal_sessions",
        }
        for revision_id, expected_parent in chain.items():
            with self.subTest(revision=revision_id):
                revision = self.script.get_revision(revision_id)
                self.assertIsNotNone(revision)
                self.assertEqual(revision.down_revision, expected_parent)

    def test_heym_events_revision_follows_mcp_chat_tool_revision(self) -> None:
        heym_events_revision = self.script.get_revision("107_add_heym_events")

        self.assertIsNotNone(heym_events_revision)
        self.assertEqual(heym_events_revision.down_revision, "106_add_mcp_chat_tool")

    def test_alerts_revision_follows_heym_events_revision(self) -> None:
        alerts_revision = self.script.get_revision("108_add_alerts")

        self.assertIsNotNone(alerts_revision)
        self.assertEqual(alerts_revision.down_revision, "107_add_heym_events")

    def test_mcp_chat_tool_revision_follows_rag_credential_revision(self) -> None:
        chat_tool_revision = self.script.get_revision("106_add_mcp_chat_tool")

        self.assertIsNotNone(chat_tool_revision)
        self.assertEqual(chat_tool_revision.down_revision, "105_add_rag_credential_type")

    def test_rag_credential_revision_follows_cron_slot_revision(self) -> None:
        rag_revision = self.script.get_revision("105_add_rag_credential_type")

        self.assertIsNotNone(rag_revision)
        self.assertEqual(rag_revision.down_revision, "104_add_cron_slot_claims")

    def test_cron_slot_claims_revision_follows_google_drive_revision(self) -> None:
        cron_slot_revision = self.script.get_revision("104_add_cron_slot_claims")

        self.assertIsNotNone(cron_slot_revision)
        self.assertEqual(
            cron_slot_revision.down_revision,
            "103_add_google_drive_cred_type",
        )

    def test_live_execution_snapshot_revision_follows_opencode_revision(self) -> None:
        live_execution_revision = self.script.get_revision("101_add_live_execution_snapshots")

        self.assertIsNotNone(live_execution_revision)
        self.assertEqual(
            live_execution_revision.down_revision,
            "100_add_opencode_credential_type",
        )

    def test_live_and_user_ai_heads_are_merged(self) -> None:
        merge_revision = self.script.get_revision("102_merge_user_ai_live_heads")

        self.assertIsNotNone(merge_revision)
        self.assertEqual(
            set(merge_revision.down_revision),
            {"101_add_user_ai_defaults", "101_add_live_execution_snapshots"},
        )

    def test_opencode_revision_follows_board_shares(self) -> None:
        opencode_revision = self.script.get_revision("100_add_opencode_credential_type")

        self.assertIsNotNone(opencode_revision)
        self.assertEqual(opencode_revision.down_revision, "099_add_board_shares")

    def test_user_ai_defaults_revision_follows_opencode(self) -> None:
        ai_defaults_revision = self.script.get_revision("101_add_user_ai_defaults")

        self.assertIsNotNone(ai_defaults_revision)
        self.assertEqual(ai_defaults_revision.down_revision, "100_add_opencode_credential_type")

    def test_revision_ids_fit_default_alembic_version_column(self) -> None:
        for revision in self.script.walk_revisions():
            with self.subTest(revision=revision.revision):
                self.assertLessEqual(len(revision.revision), 32)

    def test_plugins_revision_follows_workflow_timeout(self) -> None:
        plugins_revision = self.script.get_revision("090_add_plugins_table")

        self.assertIsNotNone(plugins_revision)
        self.assertEqual(plugins_revision.down_revision, "089_workflow_timeout")

    def test_dashboard_queue_revision_follows_plugins_revision(self) -> None:
        dashboard_revision = self.script.get_revision("091_dashboard_chat_queue")

        self.assertIsNotNone(dashboard_revision)
        self.assertEqual(dashboard_revision.down_revision, "090_add_plugins_table")

    def test_sentry_revision_follows_dashboard_queue_revision(self) -> None:
        sentry_revision = self.script.get_revision("092_add_sentry_credential_type")

        self.assertIsNotNone(sentry_revision)
        self.assertEqual(sentry_revision.down_revision, "091_dashboard_chat_queue")

    def test_codex_revision_follows_sentry_revision(self) -> None:
        codex_revision = self.script.get_revision("093_add_codex_node_support")

        self.assertIsNotNone(codex_revision)
        self.assertEqual(codex_revision.down_revision, "092_add_sentry_credential_type")

    def test_jira_revision_follows_codex_revision(self) -> None:
        jira_revision = self.script.get_revision("095_add_jira_credential_type")

        self.assertIsNotNone(jira_revision)
        self.assertEqual(jira_revision.down_revision, "093_add_codex_node_support")

    def test_file_team_shares_revision_follows_codex_revision(self) -> None:
        file_team_shares_revision = self.script.get_revision("094_add_file_team_shares")

        self.assertIsNotNone(file_team_shares_revision)
        self.assertEqual(file_team_shares_revision.down_revision, "093_add_codex_node_support")

    def test_jira_and_file_team_share_heads_are_merged(self) -> None:
        merge_revision = self.script.get_revision("096_merge_jira_file_heads")

        self.assertIsNotNone(merge_revision)
        self.assertEqual(
            set(merge_revision.down_revision),
            {"095_add_jira_credential_type", "094_add_file_team_shares"},
        )

    def test_github_and_supabase_revisions_are_merged(self) -> None:
        merge_revision = self.script.get_revision("080_merge_github_supabase_heads")

        self.assertIsNotNone(merge_revision)
        self.assertEqual(
            set(merge_revision.down_revision),
            {"077_add_github_credential_type", "079_add_supabase_credential_type"},
        )

    def test_notion_revision_follows_merged_head(self) -> None:
        notion_revision = self.script.get_revision("081_add_notion_credential_type")

        self.assertIsNotNone(notion_revision)
        self.assertEqual(notion_revision.down_revision, "080_merge_github_supabase_heads")

    def test_notion_and_pgvector_revisions_are_merged(self) -> None:
        merge_revision = self.script.get_revision("082_merge_notion_pgvector_heads")

        self.assertIsNotNone(merge_revision)
        self.assertEqual(
            set(merge_revision.down_revision),
            {"081_add_notion_credential_type", "9cbd3c82d23b"},
        )

    def test_linear_revision_follows_pgvector_head(self) -> None:
        linear_revision = self.script.get_revision("9d1f2a3b4c5d")

        self.assertIsNotNone(linear_revision)
        self.assertEqual(linear_revision.down_revision, "9cbd3c82d23b")

    def test_linear_and_notion_revisions_are_merged(self) -> None:
        merge_revision = self.script.get_revision("083_merge_linear_notion_heads")

        self.assertIsNotNone(merge_revision)
        self.assertEqual(
            set(merge_revision.down_revision),
            {"082_merge_notion_pgvector_heads", "9d1f2a3b4c5d"},
        )
