"""GPT Image models must get output_format, not the DALL-E-only response_format."""

import unittest
from unittest.mock import MagicMock

from openai.types import Image, ImagesResponse

from app.db.models import CredentialType
from app.services.llm_service import LLMService

_SAMPLE_PIXEL_DATA_URL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

_GPT_IMAGE_MODELS = (
    "gpt-image-1",
    "gpt-image-1-mini",
    "gpt-image-1.5",
    "gpt-image-2",
    "gpt-image-2.5-sunburst",
    "chatgpt-image-latest",
)


class TestGptImageRequestParams(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.service = LLMService(CredentialType.openai, "sk-test", None)
        self.mock_client = MagicMock()
        response = ImagesResponse(created=1710000000, data=[Image(b64_json="aGVsbG8=")])
        self.mock_client.images.generate.return_value = response
        self.mock_client.images.edit.return_value = response
        self.service._get_client = MagicMock(return_value=(self.mock_client, "OpenAI"))  # type: ignore[method-assign]

    async def test_generation_uses_output_format_for_gpt_image_models(self) -> None:
        for model in _GPT_IMAGE_MODELS:
            with self.subTest(model=model):
                await self.service.execute_image_generation(model=model, prompt="a cat")
                kwargs = self.mock_client.images.generate.call_args.kwargs
                self.assertEqual(kwargs["output_format"], "png")
                self.assertNotIn("response_format", kwargs)

    async def test_edit_uses_output_format_for_gpt_image_models(self) -> None:
        for model in _GPT_IMAGE_MODELS:
            with self.subTest(model=model):
                await self.service.execute_image_edit(
                    model=model, prompt="add a hat", image_input=_SAMPLE_PIXEL_DATA_URL
                )
                kwargs = self.mock_client.images.edit.call_args.kwargs
                self.assertEqual(kwargs["output_format"], "png")
                self.assertNotIn("response_format", kwargs)

    async def test_generation_uses_response_format_for_other_models(self) -> None:
        for model in ("dall-e-3", "stable-diffusion-xl"):
            with self.subTest(model=model):
                await self.service.execute_image_generation(model=model, prompt="a cat")
                kwargs = self.mock_client.images.generate.call_args.kwargs
                self.assertEqual(kwargs["response_format"], "b64_json")
                self.assertNotIn("output_format", kwargs)

    async def test_edit_uses_response_format_for_other_models(self) -> None:
        for model in ("dall-e-2", "stable-diffusion-xl"):
            with self.subTest(model=model):
                await self.service.execute_image_edit(
                    model=model, prompt="add a hat", image_input=_SAMPLE_PIXEL_DATA_URL
                )
                kwargs = self.mock_client.images.edit.call_args.kwargs
                self.assertEqual(kwargs["response_format"], "b64_json")
                self.assertNotIn("output_format", kwargs)


if __name__ == "__main__":
    unittest.main()
