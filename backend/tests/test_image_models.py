"""Recognising image models by name."""

import unittest

from app.services.image_models import is_image_model, is_openrouter_base_url, only_draws


class ImageModelNameTests(unittest.TestCase):
    def test_models_that_draw(self) -> None:
        for name in (
            "gemini-nano-banana-3",
            "gemini-3.1-flash-image",
            "google/gemini-3-pro-image",
            "imagen-4.0-generate-001",
            "gpt-image-2",
            "chatgpt-image-latest",
            "dall-e-3",
            "openai/gpt-5-image",
            "black-forest-labs/flux.2-pro",
            "bytedance-seed/seedream-4.5",
            "stable-diffusion-3.5-large",
        ):
            with self.subTest(name):
                self.assertTrue(is_image_model(name))

    def test_models_that_do_not(self) -> None:
        for name in (
            "gemini-helium",
            "gemini-3-flash",
            "gpt-5.4",
            "claude-opus-5",
            "gpt-4o-vision",
            "multimodal-image-embedding",
            "image-to-text-large",
            "imagine-video-1",
            "influx-coder",
        ):
            with self.subTest(name):
                self.assertFalse(is_image_model(name))

    def test_only_a_gpt_model_with_an_image_tool_also_chats(self) -> None:
        for name in ("gemini-nano-banana-3", "gemini-3.1-flash-image", "gpt-image-2", "dall-e-3"):
            with self.subTest(name):
                self.assertTrue(only_draws(name))
        for name in ("openai/gpt-5-image", "gpt-5.4-image-2", "gemini-helium", "gpt-5.4"):
            with self.subTest(name):
                self.assertFalse(only_draws(name))


class OpenRouterHostTests(unittest.TestCase):
    def test_only_the_host_itself_counts(self) -> None:
        self.assertTrue(is_openrouter_base_url("https://openrouter.ai/api/v1"))
        for url in (
            "https://openrouter.ai.example.com/v1",
            "https://example.com/openrouter.ai",
            "",
        ):
            with self.subTest(url):
                self.assertFalse(is_openrouter_base_url(url))


if __name__ == "__main__":
    unittest.main()
