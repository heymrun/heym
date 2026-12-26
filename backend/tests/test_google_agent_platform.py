"""Gemini on Google Cloud's Agent Platform (Vertex AI) through a Google credential."""

import asyncio
import json
import unittest
import uuid
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import openai
from fastapi import HTTPException

from app.api.credentials import (
    get_public_credential_fields,
    merge_credential_config_for_update,
    validate_credential_config,
)
from app.db.models import CredentialType
from app.services.google_endpoint import (
    AGENT_PLATFORM_CONTEXT_WINDOW,
    AGENT_PLATFORM_MODELS,
    GOOGLE_OPENAI_BASE_URL,
    agent_platform_base_url,
    agent_platform_model_url,
    agent_platform_thinking_level,
    google_base_url,
    is_agent_platform_base_url,
    llm_base_url,
)
from app.services.llm_chat_bridge import completion_caller, gateway_protocol, open_chat_round
from app.services.llm_provider import (
    fetch_models,
    get_agent_platform_models,
    get_default_google_models,
)
from app.services.llm_service import LLMService
from app.services.llm_trace import LLMTraceContext
from app.services.openai_client import create_google_client
from app.services.ssrf_guard import SsrfBlockedError
from tests.agent_platform_fake import (
    AI_STUDIO_CHAT_URL,
    BASE,
    CONFIG,
    KEY,
    MODEL,
    MODEL_URL,
    PROJECT,
    FakeGoogleCase,
    answer,
    chat_answer,
    signed_text,
)

INSPECT = {"name": "inspect", "parameters": {"type": "object", "properties": {}}}
PIXEL = "data:image/png;base64,iVBORw0KGgo="


def _models(config: dict[str, Any]) -> list[Any]:
    return asyncio.run(fetch_models(CredentialType.google, config))


class TestBaseUrl(unittest.TestCase):
    def test_each_kind_of_location_has_its_own_host(self) -> None:
        for location, host in (
            ("global", "aiplatform.googleapis.com"),
            ("eu", "aiplatform.eu.rep.googleapis.com"),
            ("us", "aiplatform.us.rep.googleapis.com"),
            ("europe-west4", "europe-west4-aiplatform.googleapis.com"),
        ):
            with self.subTest(location=location):
                url = agent_platform_base_url(PROJECT, location)
                self.assertEqual(
                    url,
                    f"https://{host}/v1/projects/{PROJECT}/locations/{location}/publishers/google",
                )
                self.assertTrue(is_agent_platform_base_url(url))
                self.assertTrue(is_agent_platform_base_url(url + "/"))

    def test_malformed_values_are_refused(self) -> None:
        for project_id in (
            "short",
            "Demo-Project",
            "1demo-project",
            "demo-project-",
            "demo/project",
            "demo-project/../other",
            "demo-project@evil.example",
            "demo project",
            "demo-project\n",
            "a" * 31,
        ):
            with self.subTest(project_id=project_id), self.assertRaises(ValueError):
                agent_platform_base_url(project_id, "global")
        for location in (
            "",
            "EU",
            "evil.example/",
            "evil.example#",
            "europe-west4.evil.example",
            "europe-west",
            "global/../eu",
            "europe-west4\n",
        ):
            with self.subTest(location=location), self.assertRaises(ValueError):
                agent_platform_base_url(PROJECT, location)

    def test_no_project_means_ai_studio(self) -> None:
        for config in (
            {"api_key": KEY},
            {"api_key": KEY, "project_id": "", "location": "eu"},
            {"api_key": KEY, "project_id": "  "},
            {"api_key": KEY, "base_url": "https://evil.example"},
        ):
            with self.subTest(config=config):
                self.assertEqual(google_base_url(config), GOOGLE_OPENAI_BASE_URL)
                self.assertEqual(llm_base_url("google", config), GOOGLE_OPENAI_BASE_URL)

    def test_location_defaults_to_global(self) -> None:
        self.assertEqual(google_base_url({"project_id": PROJECT}), BASE)

    def test_other_credential_types_keep_their_own_base_url(self) -> None:
        for credential_type in (CredentialType.openai, CredentialType.custom, "custom"):
            self.assertIsNone(llm_base_url(credential_type, {"project_id": PROJECT}))
            self.assertEqual(
                llm_base_url(credential_type, {"base_url": "https://llm.example/v1"}),
                "https://llm.example/v1",
            )

    def test_official_openai_ignores_only_the_url_of_an_openai_credential(self) -> None:
        config = {"base_url": "https://gateway.example/v1"}
        self.assertIsNone(llm_base_url("openai", config, official_openai=True))
        self.assertEqual(llm_base_url("openai", config), config["base_url"])
        self.assertEqual(llm_base_url("custom", config, official_openai=True), config["base_url"])
        self.assertEqual(llm_base_url("google", CONFIG, official_openai=True), BASE)

    def test_a_lookalike_is_not_agent_platform(self) -> None:
        path = f"/v1/projects/{PROJECT}/locations/global/publishers/google"
        for url in (
            None,
            "",
            GOOGLE_OPENAI_BASE_URL,
            "https://opencode.ai/inference/go/v1",
            f"http://aiplatform.googleapis.com{path}",
            f"https://aiplatform.googleapis.com.evil.example{path}",
            f"https://evil.example{path}",
            f"https://eu-aiplatform.googleapis.com{path}",
            f"https://aiplatform.googleapis.com{path}/extra",
            MagicMock(),
        ):
            with self.subTest(url=url):
                self.assertFalse(is_agent_platform_base_url(url))

    def test_a_typed_model_id_cannot_change_the_path(self) -> None:
        for model in (MODEL, f"google/{MODEL}", f"models/{MODEL}", f"publishers/google/{MODEL}"):
            self.assertEqual(agent_platform_model_url(BASE, model), MODEL_URL)
        for model in ("", "../secrets", "a/b", "gemini?key=1", "gemini:predict", "gem ini"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                agent_platform_model_url(BASE, model)


class TestModels(unittest.TestCase):
    def test_gemini_helium_is_the_default_on_global(self) -> None:
        models = _models(CONFIG)

        self.assertEqual([model.id for model in models if model.is_default], [MODEL])
        self.assertEqual(models[0].id, MODEL)
        for model in models:
            self.assertFalse(model.supports_batch)
            self.assertFalse(model.supports_responses)
            self.assertEqual(model.context_window, AGENT_PLATFORM_CONTEXT_WINDOW)

    def test_gemini_helium_is_not_offered_in_the_eu(self) -> None:
        models = _models({**CONFIG, "location": "eu"})

        self.assertNotIn(MODEL, [model.id for model in models])
        self.assertEqual([m.id for m in models if m.is_default], ["gemini-4-hydrogen"])

    def test_a_region_offers_only_what_regions_serve(self) -> None:
        models = _models({**CONFIG, "location": "europe-west4"})

        self.assertEqual([m.id for m in models if m.is_default], ["gemini-2.5-flash"])
        self.assertFalse({MODEL, "gemini-4-hydrogen"} & {model.id for model in models})

    def test_pickers_that_take_the_last_model_get_a_text_model(self) -> None:
        for location in ("global", "us", "eu", "europe-west4"):
            self.assertNotIn("image", _models({**CONFIG, "location": location})[-1].name.lower())

    def test_every_maintained_model_has_a_usable_id(self) -> None:
        for model in AGENT_PLATFORM_MODELS:
            self.assertTrue(agent_platform_model_url(BASE, model.id))

    def test_ai_studio_still_lists_from_google(self) -> None:
        with patch("app.services.llm_provider.fetch_google_models") as fetch:
            fetch.return_value = []
            _models({"api_key": KEY})
        fetch.assert_called_once_with(KEY)


class TestThinkingLevel(unittest.TestCase):
    def test_an_effort_becomes_the_closest_level_the_model_accepts(self) -> None:
        for model, effort, level in (
            ("gemini-helium", "low", "LOW"),
            ("gemini-helium", "xhigh", "XHIGH"),
            ("gemini-helium", "max", "XHIGH"),
            ("gemini-helium", "none", "MINIMAL"),
            ("models/gemini-helium", "high", "HIGH"),
            ("gemini-4-argon", "max", "HIGH"),
            ("gemini-4-argon", "none", "LOW"),
            ("gemini-3.8-flash", "xhigh", "HIGH"),
            ("gemini-helium", None, None),
            ("gemini-helium", "", None),
            ("gemini-helium", "unknown", None),
            ("gemini-nano-banana-3", "high", None),
            ("gemini-2.5-flash", "high", None),
            ("a-typed-model", "high", None),
        ):
            with self.subTest(model=model, effort=effort):
                self.assertEqual(agent_platform_thinking_level(model, effort), level)

    def test_every_offered_effort_is_sent_as_it_is(self) -> None:
        for model in get_agent_platform_models("global"):
            self.assertFalse(model.is_reasoning)
            for effort in model.reasoning_efforts:
                with self.subTest(model=model.id, effort=effort):
                    self.assertEqual(
                        agent_platform_thinking_level(model.id, effort), effort.upper()
                    )

    def test_ai_studio_models_offer_no_effort(self) -> None:
        self.assertTrue(all(not m.reasoning_efforts for m in get_default_google_models()))


class TestCredentialFields(unittest.TestCase):
    def _merge(self, stored: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
        return merge_credential_config_for_update(CredentialType.google, stored, incoming)

    def test_project_and_location_change_without_the_key(self) -> None:
        self.assertEqual(
            self._merge({"api_key": KEY}, {"api_key": "", "project_id": PROJECT, "location": "eu"}),
            {"api_key": KEY, "project_id": PROJECT, "location": "eu"},
        )
        self.assertEqual(self._merge(CONFIG, {"location": "us"}), {**CONFIG, "location": "us"})

    def test_a_blank_project_goes_back_to_ai_studio(self) -> None:
        self.assertEqual(
            self._merge(CONFIG, {"api_key": "", "project_id": "", "location": ""}),
            {"api_key": KEY},
        )

    def test_a_new_key_keeps_the_project(self) -> None:
        self.assertEqual(self._merge(CONFIG, {"api_key": "new"}), {**CONFIG, "api_key": "new"})

    def test_the_editor_gets_both_fields_and_never_the_key(self) -> None:
        self.assertEqual(
            get_public_credential_fields(CredentialType.google, CONFIG),
            {"project_id": PROJECT, "location": "global"},
        )
        self.assertEqual(
            get_public_credential_fields(CredentialType.google, {"api_key": KEY}),
            {"project_id": None, "location": None},
        )

    def test_malformed_fields_are_a_400_that_names_the_field(self) -> None:
        for field, value in (("project_id", "Bad Project"), ("location", "evil.example/")):
            with self.subTest(field=field), self.assertRaises(HTTPException) as raised:
                validate_credential_config(CredentialType.google, {**CONFIG, field: value})
            self.assertEqual(raised.exception.status_code, 400)
            self.assertIn(field, raised.exception.detail)
        validate_credential_config(CredentialType.google, CONFIG)
        validate_credential_config(CredentialType.google, {"api_key": KEY})


class TestClient(FakeGoogleCase):
    def test_ai_studio_keeps_its_url_and_headers(self) -> None:
        self.google.will_answer(chat_answer("hi"))
        client = create_google_client(api_key=KEY, base_url=GOOGLE_OPENAI_BASE_URL, session_id="c")

        self.assertIsNone(gateway_protocol(client, "gemini-2.5-flash"))
        completion_caller(client, "gemini-2.5-flash")(
            model="gemini-2.5-flash", messages=[{"role": "user", "content": "hi"}]
        )

        request = self.google.requests[0]
        self.assertEqual(str(request.url), AI_STUDIO_CHAT_URL)
        self.assertEqual(request.headers["authorization"], f"Bearer {KEY}")
        self.assertNotIn("x-goog-api-key", request.headers)

    def test_agent_platform_gets_the_key_in_its_own_header_only(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        client = create_google_client(api_key=KEY, base_url=BASE, session_id="conversation-1")

        self.assertEqual(gateway_protocol(client, "any-model"), "google")
        response = completion_caller(client, MODEL)(
            model=MODEL, messages=[{"role": "user", "content": "Say hi"}]
        )

        request = self.google.requests[0]
        self.assert_agent_platform_request(request)
        self.assertEqual(request.method, "POST")
        self.assertIn("heym", request.headers["user-agent"].lower())
        self.assertNotIn("conversation-1", str(request.headers))
        self.assertEqual(
            self.google.body()["contents"], [{"role": "user", "parts": [{"text": "Say hi"}]}]
        )
        self.assertEqual(response.choices[0].message.content, "Hi!")
        self.assertEqual(response.usage.prompt_tokens, 36)
        self.assertEqual(response.usage.completion_tokens, 26)

    def test_a_chat_round_arrives_in_one_piece(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        client = create_google_client(api_key=KEY, base_url=BASE)

        response = open_chat_round(
            client, model=MODEL, messages=[{"role": "user", "content": "Say hi"}]
        )

        self.assertEqual(response.choices[0].message.content, "Hi!")

    def test_googles_own_message_is_the_error(self) -> None:
        for status, kind, message in (
            (401, openai.AuthenticationError, "API keys are not supported by this API."),
            (
                403,
                openai.PermissionDeniedError,
                "The provided API key has an IP address restriction. The originating IP address "
                "of the call (203.0.113.7) violates this restriction.",
            ),
            (429, openai.RateLimitError, "Resource exhausted. Please try again later."),
        ):
            with self.subTest(status=status):
                self.google.answers.clear()
                self.google.will_answer(
                    {"error": {"code": status, "message": message, "status": "X"}}, status=status
                )
                client = create_google_client(api_key=KEY, base_url=BASE)
                with self.assertRaises(kind) as raised:
                    completion_caller(client, MODEL)(
                        model=MODEL, messages=[{"role": "user", "content": "hi"}]
                    )
                self.assertEqual(str(raised.exception), f"Error code: {status} - {message}")
                self.assertEqual(raised.exception.status_code, status)


class TestSignedTextAnswers(FakeGoogleCase):
    """Chat keeps plain text, so the signature is put back from memory."""

    def _ask(self, session_id: str, messages: list[dict[str, Any]], model: str = MODEL) -> None:
        client = create_google_client(api_key=KEY, base_url=BASE, session_id=session_id)
        completion_caller(client, model)(model=model, messages=messages)

    def _follow_up(self, first_answer: str = "Hi!") -> list[dict[str, Any]]:
        return [
            {"role": "user", "content": "Say hi\n\nDate: later than the first time"},
            {"role": "assistant", "content": first_answer},
            {"role": "user", "content": "Again"},
        ]

    def test_a_signed_answer_is_sent_back_unchanged_in_its_conversation(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        self._ask("conversation-1", [{"role": "user", "content": "Say hi"}])
        self._ask("conversation-1", self._follow_up())

        self.assertEqual(
            self.google.body()["contents"][1], {"role": "model", "parts": [signed_text("Hi!")]}
        )

    def test_the_signature_stays_in_its_conversation_model_and_text(self) -> None:
        plain = {"role": "model", "parts": [{"text": "Hi!"}]}
        self.google.will_answer(answer(signed_text("Hi!")))
        self._ask("conversation-1", [{"role": "user", "content": "Say hi"}])

        self._ask("conversation-2", self._follow_up())
        self.assertEqual(self.google.body()["contents"][1], plain)
        self._ask("conversation-1", self._follow_up(), model="gemini-4-hydrogen")
        self.assertEqual(self.google.body()["contents"][1], plain)
        self._ask("conversation-1", self._follow_up("Hi! (edited)"))
        self.assertEqual(self.google.body()["contents"][1]["parts"], [{"text": "Hi! (edited)"}])

    def test_without_a_conversation_nothing_is_remembered(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        client = create_google_client(api_key=KEY, base_url=BASE)
        for messages in ([{"role": "user", "content": "Say hi"}], self._follow_up()):
            completion_caller(client, MODEL)(model=MODEL, messages=messages)

        self.assertEqual(self.google.body()["contents"][1]["parts"], [{"text": "Hi!"}])


class TestLLMService(FakeGoogleCase):
    def setUp(self) -> None:
        super().setUp()
        self.trace = self.patch("app.services.llm_service.record_llm_trace")

    def _service(self, **kwargs: Any) -> LLMService:
        return LLMService(
            CredentialType.google,
            KEY,
            BASE,
            trace_context=LLMTraceContext(
                user_id=uuid.uuid4(), credential_id=uuid.uuid4(), session_id="conversation-1"
            ),
            **kwargs,
        )

    async def test_text_counts_thinking_as_output(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))

        result = await self._service().execute(MODEL, "Be brief", "Say hi")

        self.assert_agent_platform_request(self.google.requests[0])
        self.assertEqual(result["text"], "Hi!")
        self.assertEqual(self.google.body()["systemInstruction"], {"parts": [{"text": "Be brief"}]})
        recorded = self.trace.call_args.kwargs
        self.assertEqual(recorded["prompt_tokens"], 36)
        self.assertEqual(recorded["completion_tokens"], 26)
        self.assertEqual(recorded["provider"], "Google")

    async def test_the_responses_toggle_does_not_leave_generate_content(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))

        await self._service(use_responses_api=True).execute(MODEL, None, "Say hi")

        self.assert_agent_platform_request(self.google.requests[0])

    async def test_a_tool_round_sends_signed_parts_back_unchanged(self) -> None:
        call = {
            "functionCall": {"name": "inspect", "args": {"depth": 2}, "id": "call-1"},
            "thoughtSignature": "sig-call",
        }
        self.google.will_answer(
            answer(signed_text("Let me look.", "sig-plan"), call), answer(signed_text("Done"))
        )

        result = await self._service().execute_with_tools(
            MODEL, None, "inspect this", [INSPECT], MagicMock(return_value={"ok": True})
        )

        self.assertEqual(result["text"], "Done")
        for request in self.google.requests:
            self.assert_agent_platform_request(request)
        contents = self.google.body()["contents"]
        self.assertEqual(
            contents[1],
            {"role": "model", "parts": [signed_text("Let me look.", "sig-plan"), call]},
        )
        reply = contents[2]["parts"][0]["functionResponse"]
        self.assertEqual((reply["name"], reply["id"]), ("inspect", "call-1"))

    async def test_json_output(self) -> None:
        self.google.will_answer(answer(signed_text('```json\n{"name": "Ada"}\n```')))

        result = await self._service().execute(
            MODEL, None, "Who?", response_format={"type": "json_object"}, content_only=True
        )

        self.assertEqual(json.loads(result["text"]), {"name": "Ada"})

    async def test_image_input(self) -> None:
        self.google.will_answer(answer(signed_text("A pixel")))

        await self._service().execute(MODEL, None, "What is this?", image_input=PIXEL)

        self.assertIn(
            {"inlineData": {"mimeType": "image/png", "data": "iVBORw0KGgo="}},
            self.google.body()["contents"][0]["parts"],
        )

    async def _generation(self, base_url: str = BASE, model: str = MODEL, **kwargs: Any) -> Any:
        self.google.will_answer(answer(signed_text("Hi!")))
        service = LLMService(CredentialType.google, KEY, base_url)
        await service.execute(model, None, "Say hi", **kwargs)
        return self.google.body().get("generationConfig")

    async def test_reasoning_effort_and_temperature_go_out_together(self) -> None:
        self.assertEqual(
            await self._generation(temperature=0.2, reasoning_effort="high"),
            {"temperature": 0.2, "thinkingConfig": {"thinkingLevel": "HIGH"}},
        )
        self.assertEqual(await self._generation(temperature=0.2), {"temperature": 0.2})
        # A model whose levels are not known runs with Google's default.
        self.assertIsNone(await self._generation(model="gemini-5-test", reasoning_effort="high"))

    async def test_extra_params_win_over_the_effort(self) -> None:
        own = {"thinkingConfig": {"thinkingLevel": "LOW"}}
        self.assertEqual(
            await self._generation(
                reasoning_effort="high", extra_body={"generationConfig": dict(own)}
            ),
            own,
        )

    async def test_a_quick_request_asks_for_the_lowest_level(self) -> None:
        for model, level in ((MODEL, "MINIMAL"), ("gemini-4-hydrogen", "LOW")):
            with self.subTest(model=model):
                self.assertEqual(
                    await self._generation(model=model, extra_body={"disable_reasoning": True}),
                    {"thinkingConfig": {"thinkingLevel": level}},
                )
                self.assertNotIn("disable_reasoning", self.google.body())
                completion_caller(create_google_client(api_key=KEY, base_url=BASE), model)(
                    model=model,
                    messages=[{"role": "user", "content": "hi"}],
                    extra_body={"disable_reasoning": True},
                )
                self.assertEqual(
                    self.google.body()["generationConfig"],
                    {"thinkingConfig": {"thinkingLevel": level}},
                )

    async def test_the_trace_shows_the_level_that_was_sent(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        await self._service().execute(MODEL, None, "Say hi", reasoning_effort="low")
        self.assertEqual(
            self.trace.call_args.kwargs["request"]["generationConfig"],
            {"thinkingConfig": {"thinkingLevel": "LOW"}},
        )

    async def test_a_linked_image_is_sent_with_the_request(self) -> None:
        self.google.will_answer(answer(signed_text("A pixel")))
        load = self.patch("app.services.llm_transport_gemini.load_image_bytes")
        load.return_value = (b"pixel", "image/png")

        await self._service().execute(MODEL, None, "What?", image_input="https://a.example/x.png")

        self.assertIn(
            {"inlineData": {"mimeType": "image/png", "data": "cGl4ZWw="}},
            self.google.body()["contents"][0]["parts"],
        )

    async def test_a_link_heym_cannot_use_is_left_to_google(self) -> None:
        self.google.will_answer(answer(signed_text("?")))
        load = self.patch("app.services.llm_transport_gemini.load_image_bytes")
        link = "https://a.example/x.png"
        for outcome in (SsrfBlockedError("blocked"), [(b"<html>", "text/html")]):
            with self.subTest(outcome=outcome):
                load.side_effect = outcome
                await self._service().execute(MODEL, None, "What?", image_input=link)
                self.assertIn(
                    {"fileData": {"mimeType": "image/png", "fileUri": link}},
                    self.google.body()["contents"][0]["parts"],
                )

    async def test_a_private_address_is_never_fetched(self) -> None:
        self.google.will_answer(answer(signed_text("?")))
        link = "http://169.254.169.254/latest/meta-data/x.png"
        with patch("app.services.image_input.get_guarded_http_client") as http:
            await self._service().execute(MODEL, None, "What?", image_input=link)
        http.assert_not_called()

    async def _image_request(self, base_url: str | None, image_input: str | None) -> httpx.Request:
        seen: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            part = {"inlineData": {"mimeType": "image/png", "data": "cGl4ZWw="}}
            return httpx.Response(200, json=answer(part))

        real_client = httpx.AsyncClient
        service = LLMService(CredentialType.google, KEY, base_url)
        with patch(
            "app.services.llm_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(respond), **kwargs
            ),
        ):
            if image_input is None:
                result = await service.execute_image_generation("gemini-3.1-flash-image", "a cat")
            else:
                result = await service.execute_image_edit(
                    "gemini-3.1-flash-image", "add a hat", image_input
                )
        self.assertEqual(result["image"], "data:image/png;base64,cGl4ZWw=")
        return seen[0]

    async def test_images_are_made_and_edited_on_agent_platform(self) -> None:
        for image_input in (None, PIXEL):
            with self.subTest(edit=image_input is not None):
                request = await self._image_request(BASE, image_input)
                self.assert_agent_platform_request(
                    request, f"{BASE}/models/gemini-3.1-flash-image:generateContent"
                )
                self.assertEqual(json.loads(request.content)["contents"][0]["role"], "user")

    async def test_ai_studio_images_keep_their_url(self) -> None:
        request = await self._image_request(GOOGLE_OPENAI_BASE_URL, None)

        self.assertEqual(
            str(request.url),
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-3.1-flash-image:generateContent",
        )
        self.assertEqual(json.loads(request.content)["contents"], [{"parts": [{"text": "a cat"}]}])

    def test_image_part_ignores_url_fragment_when_guessing_mime_type(self) -> None:
        from app.services.llm_transport_gemini import _image_part

        part = _image_part("https://a.example/chart.png?v=1#section")
        self.assertEqual(
            part,
            {"fileData": {"mimeType": "image/png", "fileUri": "https://a.example/chart.png?v=1#section"}},
        )

    def test_in_googles_words_unwraps_nested_error_envelope(self) -> None:
        from openai import PermissionDeniedError

        from app.services.llm_transport_gemini import _in_googles_words

        response = httpx.Response(
            403,
            request=httpx.Request("POST", f"{BASE}/models/{MODEL}:generateContent"),
            json={"error": {"code": 403, "message": "API key not valid for this project."}},
        )
        exc = PermissionDeniedError(
            "Error code: 403 - raw",
            response=response,
            body={"error": {"code": 403, "message": "API key not valid for this project."}},
        )
        rewritten = _in_googles_words(exc)
        self.assertEqual(str(rewritten), "Error code: 403 - API key not valid for this project.")


if __name__ == "__main__":
    unittest.main()
