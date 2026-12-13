"""Regression tests for LLM node image output with leftover jsonOutputEnabled."""

import unittest
from typing import Any
from unittest.mock import MagicMock, patch

from openai.types import Image, ImagesResponse

from app.db.models import CredentialType
from app.services.workflow_executor import NodeResult, WorkflowExecutor

_PIXEL_DATA_URL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
_VALID_SCHEMA = (
    '{"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}'
)
_INVALID_SCHEMA = "{not valid json"


def _openai_credential() -> MagicMock:
    cred = MagicMock()
    cred.type = CredentialType.openai
    cred.name = "openai-test"
    cred.encrypted_config = b"openai-test"
    return cred


def _chat_reply(content: str) -> MagicMock:
    message = MagicMock()
    message.content = content
    message.tool_calls = []
    choice = MagicMock()
    choice.message = message
    choice.finish_reason = "stop"
    choice.model_dump.return_value = {"message": {"content": content}}
    response = MagicMock()
    response.choices = [choice]
    response.usage.prompt_tokens = 10
    response.usage.completion_tokens = 5
    response.usage.total_tokens = 15
    return response


class LlmImageJsonOutputTests(unittest.TestCase):
    """Run real `llm_node.execute` -> `_execute_llm_node` with `jsonOutputEnabled`."""

    def setUp(self) -> None:
        self.cred = _openai_credential()
        self.openai_client = MagicMock()
        self.openai_client.base_url = "https://api.openai.com/v1"
        self.openai_client.images.generate.return_value = ImagesResponse(
            created=1,
            data=[Image(b64_json="Z2VuZXJhdGVk", revised_prompt="a vivid sunset")],
        )
        self.openai_client.images.edit.return_value = ImagesResponse(
            created=1,
            data=[Image(b64_json="ZWRpdGVk", revised_prompt="a sunset with a rainbow")],
        )
        self.openai_client.chat.completions.create.return_value = _chat_reply('{"answer": "ok"}')

    def _run_llm(
        self,
        *,
        output_type: str | None = "image",
        json_output_enabled: bool = True,
        json_output_schema: str = "",
        user_message: str = "A sunset over mountains",
        image_input_enabled: bool = False,
        image_input: str = "",
        system_instruction: str = "",
        model: str = "gpt-image-1",
    ) -> NodeResult:
        node_data: dict[str, Any] = {
            "label": "LLM",
            "credentialId": "openai-cred",
            "model": model,
            "systemInstruction": system_instruction,
            "userMessage": user_message,
            "jsonOutputEnabled": json_output_enabled,
            "jsonOutputSchema": json_output_schema,
            "imageInputEnabled": image_input_enabled,
            "imageInput": image_input,
        }
        if output_type is not None:
            node_data["outputType"] = output_type
        node = {"id": "llm-1", "type": "llm", "data": node_data}
        executor = WorkflowExecutor(nodes=[node], edges=[])
        with (
            patch.object(executor, "_get_accessible_credential", return_value=self.cred),
            patch(
                "app.services.encryption.decrypt_config",
                return_value={"api_key": "sk-test"},
            ),
            patch(
                "app.services.llm_service.create_openai_client",
                return_value=self.openai_client,
            ),
        ):
            return executor.execute_node("llm-1", {})

    def _assert_image_fields(self, output: dict[str, Any], *, expected_text: str) -> None:
        self.assertEqual(output["image"], "data:image/png;base64,Z2VuZXJhdGVk")
        self.assertEqual(output["text"], expected_text)
        self.assertEqual(output["revised_prompt"], "a vivid sunset")
        self.assertEqual(output["model"], "gpt-image-1")

    def test_image_generation_with_json_output_and_no_schema(self) -> None:
        result = self._run_llm(json_output_schema="")

        self.assertEqual(result.status, "success")
        self._assert_image_fields(result.output, expected_text="A sunset over mountains")
        self.openai_client.images.generate.assert_called_once()
        self.openai_client.chat.completions.create.assert_not_called()

    def test_image_generation_with_json_output_and_valid_schema(self) -> None:
        result = self._run_llm(json_output_schema=_VALID_SCHEMA)

        self.assertEqual(result.status, "success")
        self._assert_image_fields(result.output, expected_text="A sunset over mountains")
        self.openai_client.images.generate.assert_called_once()
        self.openai_client.chat.completions.create.assert_not_called()

    def test_image_generation_with_json_output_and_invalid_leftover_schema(self) -> None:
        result = self._run_llm(json_output_schema=_INVALID_SCHEMA)

        self.assertEqual(result.status, "success")
        self._assert_image_fields(result.output, expected_text="A sunset over mountains")
        self.openai_client.images.generate.assert_called_once()
        self.openai_client.chat.completions.create.assert_not_called()

    def test_image_edit_with_json_output_enabled(self) -> None:
        result = self._run_llm(
            json_output_schema=_INVALID_SCHEMA,
            user_message="Add a rainbow",
            image_input_enabled=True,
            image_input=_PIXEL_DATA_URL,
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output["image"], "data:image/png;base64,ZWRpdGVk")
        self.assertEqual(result.output["text"], "Add a rainbow")
        self.assertEqual(result.output["revised_prompt"], "a sunset with a rainbow")
        self.assertEqual(result.output["model"], "gpt-image-1")
        self.openai_client.images.edit.assert_called_once()
        self.openai_client.images.generate.assert_not_called()
        self.openai_client.chat.completions.create.assert_not_called()

    def test_image_generation_with_json_shaped_prompt_keeps_image_fields(self) -> None:
        result = self._run_llm(user_message='{"foo": 1}', json_output_schema=_VALID_SCHEMA)

        self.assertEqual(result.status, "success")
        self._assert_image_fields(result.output, expected_text='{"foo": 1}')
        self.assertNotIn("foo", result.output)
        self.openai_client.images.generate.assert_called_once()

    def test_text_output_with_json_output_still_returns_parsed_fields(self) -> None:
        result = self._run_llm(
            output_type="text",
            model="gpt-4o-mini",
            json_output_schema=_VALID_SCHEMA,
            user_message="Say ok",
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output, {"answer": "ok", "model": "gpt-4o-mini"})
        self.openai_client.chat.completions.create.assert_called_once()
        call_kwargs = self.openai_client.chat.completions.create.call_args.kwargs
        self.assertEqual(call_kwargs["response_format"]["type"], "json_schema")
        self.assertIn(
            "IMPORTANT: You MUST respond with valid JSON",
            call_kwargs["messages"][0]["content"],
        )

    def test_default_omitted_output_type_with_json_output_returns_parsed_fields(self) -> None:
        result = self._run_llm(
            output_type=None,
            model="gpt-4o-mini",
            json_output_schema=_VALID_SCHEMA,
            user_message="Say ok",
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output, {"answer": "ok", "model": "gpt-4o-mini"})
        self.openai_client.chat.completions.create.assert_called_once()

    def test_text_output_with_invalid_schema_still_fails(self) -> None:
        result = self._run_llm(
            output_type="text",
            model="gpt-4o-mini",
            json_output_schema=_INVALID_SCHEMA,
            user_message="Say ok",
        )

        self.assertEqual(result.status, "error")
        self.assertIn("Invalid JSON output schema", result.error or "")
        self.openai_client.chat.completions.create.assert_not_called()

    def test_text_output_with_non_json_reply_still_fails(self) -> None:
        self.openai_client.chat.completions.create.return_value = _chat_reply("not json at all")

        result = self._run_llm(
            output_type="text",
            model="gpt-4o-mini",
            json_output_schema="",
            user_message="Say ok",
        )

        self.assertEqual(result.status, "error")
        self.assertIn("LLM JSON parse error", result.error or "")
        self.openai_client.chat.completions.create.assert_called()


if __name__ == "__main__":
    unittest.main()
