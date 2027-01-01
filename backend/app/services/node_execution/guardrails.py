"""The content check of an LLM or Agent node: what goes into the model and what it answers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.services.google_endpoint import llm_base_url
from app.services.guardrails_service import (
    GuardrailCategory,
    GuardrailConfig,
    GuardrailSeverity,
    GuardrailSubject,
    GuardrailViolationError,
    check_guardrails,
)

if TYPE_CHECKING:
    from app.services.llm_trace import LLMTraceContext
    from app.services.workflow_executor import WorkflowExecutor


class GuardrailSetupError(ValueError):
    """The node's guardrails are on, but they cannot run as configured."""


def node_guardrails_config(node_data: dict) -> dict | None:
    """The guardrail settings of a node, or None when its guardrails are off."""
    if not node_data.get("guardrailsEnabled", False):
        return None
    return {
        "enabled": True,
        "categories": node_data.get("guardrailsCategories") or [],
        "severity": node_data.get("guardrailsSeverity", "medium"),
        "credential_id": node_data.get("guardrailCredentialId") or "",
        "model": node_data.get("guardrailModel") or "",
    }


@dataclass(frozen=True)
class NodeGuardrail:
    """One node's guardrails with the credential they run on."""

    config: GuardrailConfig
    credential_type: str
    api_key: str
    base_url: str | None
    model: str
    trace_context: LLMTraceContext | None

    def _check(self, text: str, subject: GuardrailSubject) -> None:
        check_guardrails(
            text=text,
            config=self.config,
            credential_type=self.credential_type,
            api_key=self.api_key,
            base_url=self.base_url,
            model=self.model,
            trace_context=self.trace_context,
            subject=subject,
        )

    def check_message(self, text: str) -> None:
        """Raise GuardrailViolationError when the message may not reach the model."""
        self._check(text, "message")

    def check_answer(self, result: dict[str, Any]) -> None:
        """Raise GuardrailViolationError when the model's answer may not leave the node.

        A failed run has no answer, and its error must stay the one the user sees. Call this
        outside the `try` that moves on to the fallback model: a block is not a model failure.
        """
        if result.get("error"):
            return
        try:
            self._check(str(result.get("text") or ""), "answer")
        except GuardrailViolationError as error:
            error.trace_id = result.get("_trace_id")
            raise

    def check_batch_answers(self, result: dict[str, Any]) -> None:
        """Take the blocked answers out of a batch and keep the others, which were paid for."""
        items = [self._checked_item(item) for item in result.get("results") or []]
        answers = [item for item in items if item.get("status") == "success"]
        result["results"] = items
        result["text"] = "\n\n".join(
            str(item["text"]) for item in answers if str(item.get("text") or "").strip()
        )
        result["completed"] = len(answers)
        result["failed"] = len(items) - len(answers)

    def _checked_item(self, item: dict[str, Any]) -> dict[str, Any]:
        if item.get("status") != "success":
            return item
        try:
            self._check(str(item.get("text") or ""), "answer")
        except GuardrailViolationError as error:
            return {**item, "status": "error", "text": "", "error": str(error)}
        return item


def load_node_guardrail(
    executor: WorkflowExecutor, config: dict | None, node_id: str | None
) -> NodeGuardrail | None:
    """The guardrail a node runs with, or None when there is nothing to check with.

    Raises GuardrailSetupError when the credential or model is missing or cannot be loaded.
    """
    if not config or not config.get("enabled"):
        return None

    credential_id = (config.get("credential_id") or "").strip()
    model = (config.get("model") or "").strip()
    if not credential_id or not model:
        raise GuardrailSetupError(
            "Guardrails are enabled but credential and model are required. "
            "Please select a Guardrail Credential and Guardrail Model in the node."
        )

    from app.db.session import SessionLocal
    from app.services.encryption import decrypt_config

    try:
        with SessionLocal() as db:
            credential = executor._get_accessible_credential(db, credential_id)
            if not credential:
                raise GuardrailSetupError("Guardrail credential not found or not accessible.")
            credential_type = credential.type
            credential_config = decrypt_config(credential.encrypted_config)
            base_url = llm_base_url(credential_type, credential_config)
    except GuardrailSetupError:
        raise
    except Exception as e:
        raise GuardrailSetupError(f"Failed to load guardrail credential: {e}") from e

    api_key = credential_config.get("api_key")
    if not api_key:
        return None
    if base_url and credential_type.value == "custom":
        base_url = base_url.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url = base_url + "/v1"

    return NodeGuardrail(
        config=GuardrailConfig(
            enabled=True,
            categories=[
                category
                for wanted in config.get("categories") or []
                for category in GuardrailCategory
                if category.value == wanted
            ],
            severity=_severity(config.get("severity", "medium")),
        ),
        credential_type=credential_type.value,
        api_key=api_key,
        base_url=base_url,
        model=model,
        trace_context=executor._build_llm_trace_context(credential_id, node_id),
    )


def _severity(raw: object) -> GuardrailSeverity:
    try:
        return GuardrailSeverity(raw)
    except ValueError:
        return GuardrailSeverity.MEDIUM
