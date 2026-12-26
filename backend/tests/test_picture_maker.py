"""One picture from any provider: what is sent, what counts as a picture, and what is tried again."""

import base64
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from openai import APIStatusError

from app.db.models import CredentialType
from app.services import llm_service, picture_maker
from app.services.llm_service import LLMService
from app.services.picture_maker import PictureError, make_picture

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG).decode()
JPEG_URL = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
AGENT_PLATFORM = {"api_key": "g-key", "project_id": "demo-project", "location": "global"}


def _google_answer(*parts: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        json={"candidates": [{"content": {"parts": list(parts)}}]},
        request=httpx.Request("POST", "https://aiplatform.googleapis.com/x"),
    )


def _inline(data: bytes, mime: str = "image/png") -> dict:
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}


def _google_error(status: int, message: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={"error": {"code": status, "message": message}},
        request=httpx.Request("POST", "https://aiplatform.googleapis.com/x"),
    )


class GooglePictureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.sent: list[httpx.Request] = []
        self.answers: list[httpx.Response] = []

        def answer(request: httpx.Request) -> httpx.Response:
            self.sent.append(request)
            return self.answers.pop(0)

        real = httpx.AsyncClient
        for item in (
            patch.object(
                llm_service.httpx,
                "AsyncClient",
                lambda **kwargs: real(**{**kwargs, "transport": httpx.MockTransport(answer)}),
            ),
            patch.object(picture_maker, "RETRY_SECONDS", (0, 0, 0)),
        ):
            item.start()
            self.addCleanup(item.stop)

    async def _make(self, **kwargs: object) -> picture_maker.MadePicture:
        return await make_picture(
            CredentialType.google,
            AGENT_PLATFORM,
            model="gemini-nano-banana-3",
            prompt="a lighthouse",
            **kwargs,
        )

    async def test_a_new_picture_with_a_shape(self) -> None:
        self.answers = [_google_answer({"text": "Here it is."}, _inline(PNG))]
        made = await self._make(aspect_ratio="16:9")
        self.assertEqual((made.data, made.mime, made.text), (PNG, "image/png", "Here it is."))
        request = self.sent[0]
        self.assertTrue(str(request.url).endswith("/models/gemini-nano-banana-3:generateContent"))
        self.assertEqual(request.headers["x-goog-api-key"], "g-key")
        self.assertNotIn("g-key", str(request.url))
        body = json.loads(request.content)
        self.assertEqual(body["generationConfig"]["imageConfig"], {"aspectRatio": "16:9"})

    async def test_several_source_pictures_go_before_the_prompt(self) -> None:
        self.answers = [_google_answer(_inline(JPEG, "image/jpeg"))]
        made = await self._make(pictures=[PNG_URL, JPEG_URL])
        self.assertEqual(made.mime, "image/jpeg")
        parts = json.loads(self.sent[0].content)["contents"][0]["parts"]
        self.assertEqual(
            [part["inline_data"]["mime_type"] for part in parts[:2]], ["image/png", "image/jpeg"]
        )
        self.assertEqual(parts[2], {"text": "a lighthouse"})

    async def test_the_type_comes_from_the_bytes_not_from_the_provider(self) -> None:
        self.answers = [_google_answer(_inline(JPEG, "image/png"))]
        self.assertEqual((await self._make()).mime, "image/jpeg")
        self.answers = [_google_answer(_inline(b"<svg onload=alert(1)>", "image/png"))]
        with self.assertRaisesRegex(PictureError, "not a PNG"):
            await self._make()

    async def test_words_instead_of_a_picture_come_back_as_words(self) -> None:
        self.answers = [_google_answer({"text": "Paris"})]
        made = await self._make()
        self.assertEqual((made.data, made.text), (b"", "Paris"))

    async def test_a_busy_model_is_asked_again(self) -> None:
        busy = _google_error(429, "Resource exhausted.")
        self.answers = [busy, busy, _google_answer(_inline(PNG))]
        retries: list[int] = []
        made = await self._make(on_retry=retries.append)
        self.assertEqual(made.data, PNG)
        self.assertEqual(retries, [2, 3])

    async def test_a_model_that_stays_busy_says_so_in_googles_words(self) -> None:
        self.answers = [_google_error(429, "Resource exhausted.")] * picture_maker.ATTEMPTS
        with self.assertRaises(PictureError) as caught:
            await self._make()
        self.assertEqual(str(caught.exception), "Google answered 429: Resource exhausted.")
        self.assertEqual(len(self.sent), picture_maker.ATTEMPTS)

    async def test_a_refusal_is_not_tried_again(self) -> None:
        self.answers = [_google_error(403, "This key may not call the API.")]
        with self.assertRaisesRegex(PictureError, "403: This key may not call the API"):
            await self._make()
        self.assertEqual(len(self.sent), 1)


class OpenAIPictureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.images = MagicMock()
        answer = SimpleNamespace(
            data=[SimpleNamespace(b64_json=base64.b64encode(PNG).decode(), url=None)], usage=None
        )
        self.images.generate.return_value = self.images.edit.return_value = answer
        client = SimpleNamespace(images=self.images, base_url="https://example.test/v1")
        for item in (
            patch.object(LLMService, "_get_client", return_value=(client, "OpenAI")),
            patch.object(picture_maker, "RETRY_SECONDS", (0, 0, 0)),
        ):
            item.start()
            self.addCleanup(item.stop)

    async def _make(
        self, *, base_url: str | None = None, model: str = "gpt-image-2", **kwargs: object
    ) -> picture_maker.MadePicture:
        config = {"api_key": "k", "base_url": base_url} if base_url else {"api_key": "k"}
        kind = CredentialType.custom if base_url else CredentialType.openai
        return await make_picture(kind, config, model=model, prompt="a logo", **kwargs)

    async def test_a_shape_becomes_a_size(self) -> None:
        for model, ratio, size in (
            ("gpt-image-2", "1:1", "1024x1024"),
            ("gpt-image-2", "16:9", "1536x1024"),
            ("gpt-image-2", "3:4", "1024x1536"),
            ("dall-e-3", "16:9", "1792x1024"),
        ):
            with self.subTest(model=model, ratio=ratio):
                await self._make(model=model, aspect_ratio=ratio)
                self.assertEqual(self.images.generate.call_args.kwargs["size"], size)

    async def test_source_pictures_go_to_the_edit_endpoint(self) -> None:
        await self._make(pictures=[PNG_URL, JPEG_URL])
        self.images.generate.assert_not_called()
        files = self.images.edit.call_args.kwargs["image"]
        self.assertEqual([file.name for file in files], ["input.png", "input.jpeg"])

    async def test_openrouter_takes_references_and_the_shape_in_its_own_fields(self) -> None:
        await self._make(
            base_url="https://openrouter.ai/api/v1",
            model="google/gemini-3-pro-image",
            pictures=[PNG_URL],
            aspect_ratio="16:9",
        )
        self.images.edit.assert_not_called()
        self.assertEqual(
            self.images.generate.call_args.kwargs["extra_body"],
            {
                "aspect_ratio": "16:9",
                "input_references": [{"type": "image_url", "image_url": {"url": PNG_URL}}],
            },
        )

    async def test_a_host_that_only_looks_like_openrouter_is_a_plain_gateway(self) -> None:
        await self._make(base_url="https://openrouter.ai.example.com/v1", aspect_ratio="1:1")
        self.assertNotIn("extra_body", self.images.generate.call_args.kwargs)

    async def test_the_providers_message_reaches_the_user(self) -> None:
        response = httpx.Response(400, request=httpx.Request("POST", "https://example.test"))
        self.images.generate.side_effect = APIStatusError(
            "bad", response=response, body={"error": {"message": "Your request was rejected."}}
        )
        with self.assertRaisesRegex(PictureError, "answered 400: Your request was rejected"):
            await self._make()
        self.assertEqual(self.images.generate.call_count, 1)


class LLMNodeRequestTests(unittest.IsolatedAsyncioTestCase):
    """The LLM node shares these calls; what it sends stays as it was."""

    async def test_google_requests_have_no_new_field(self) -> None:
        service = LLMService(CredentialType.google, "k", None)
        for call in (
            lambda: service.execute_image_generation("gemini-3-pro-image", "a cat"),
            lambda: service.execute_image_edit("gemini-3-pro-image", "a cat", PNG_URL),
        ):
            client = MagicMock()
            client.post = AsyncMock(return_value=_google_answer(_inline(PNG)))
            with patch.object(llm_service.httpx, "AsyncClient") as factory:
                factory.return_value.__aenter__ = AsyncMock(return_value=client)
                factory.return_value.__aexit__ = AsyncMock(return_value=None)
                await call()
            body = client.post.await_args.kwargs["json"]
            self.assertEqual(body["generationConfig"], {"responseModalities": ["TEXT", "IMAGE"]})

    async def test_openai_requests_have_no_new_field_and_one_image_stays_one_file(self) -> None:
        service = LLMService(CredentialType.openai, "k", None)
        client = MagicMock()
        client.images.generate.return_value = client.images.edit.return_value = SimpleNamespace(
            data=[SimpleNamespace(b64_json=base64.b64encode(PNG).decode(), url=None)], usage=None
        )
        with patch.object(LLMService, "_get_client", return_value=(client, "OpenAI")):
            await service.execute_image_generation("gpt-image-2", "a cat")
            await service.execute_image_edit("gpt-image-2", "a cat", PNG_URL)
        self.assertNotIn("extra_body", client.images.generate.call_args.kwargs)
        self.assertEqual(client.images.edit.call_args.kwargs["image"].name, "input.png")


if __name__ == "__main__":
    unittest.main()
