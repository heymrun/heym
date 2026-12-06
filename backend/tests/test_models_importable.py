"""Heym Work imports Heym's models and access helpers without Heym's settings."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
_MODULES = (
    "app.db.models",
    "app.services.audit_format",
    "app.services.workflow_access",
    "app.services.credential_access",
    "app.services.credential_catalog",
    "app.services.dashboard_access",
    "app.services.board_access",
    "app.services.alert_access",
    "app.services.data_table_access",
    "app.services.data_table_catalog",
    "app.services.vector_store_access",
    "app.services.drive_file_access",
    "app.services.global_variable_access",
    "app.services.analytics_metrics",
    "app.services.trace_metrics",
    "app.services.llm_pricing",
    "app.services.schedule_events",
    "app.services.run_history_list",
    "app.services.run_history_meta",
    "app.services.url_redaction",
    "app.services.doc_index",
)
_PROBE = (
    "import importlib, sys\n"
    "for name in sys.argv[1:]:\n"
    "    importlib.import_module(name)\n"
    "print('config_loaded', 'app.config' in sys.modules)\n"
)


class ModelsImportableWithoutSettingsTests(unittest.TestCase):
    def test_models_and_access_helpers_import_without_secrets(self) -> None:
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"SECRET_KEY", "ENCRYPTION_KEY", "DATABASE_URL"}
        }
        result = subprocess.run(
            [sys.executable, "-c", _PROBE, *_MODULES],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("config_loaded False", result.stdout)
