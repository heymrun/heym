"""A chat round streams its text and the tool call being written, then answers in one piece."""

import json
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch

import httpx
from openai import APIError, APIStatusError, APITimeoutError

from app.services import chat_round_stream
from app.services.chat_round_stream import (
    RoundAnswer,
    RoundDraft,
    RoundProgress,
    complete_round,
    retry_step_message,
    stream_round,
)


def _chunk(
    text: str | None = None,
    calls: list[dict[str, Any]] | None = None,
    usage: Any = None,
    finish: str | None = None,
) -> SimpleNamespace:
    tool_calls = [
        SimpleNamespace(
            index=call.get("index"),
            id=call.get("id"),
            function=SimpleNamespace(name=call.get("name"), arguments=call.get("arguments")),
        )
        for call in calls or []
    ]
    delta = SimpleNamespace(content=text, tool_calls=tool_calls or None)
    choices = [] if usage is not None else [SimpleNamespace(delta=delta, finish_reason=finish)]
    return SimpleNamespace(choices=choices, usage=usage)


def _client(*responses: Any) -> MagicMock:
    client = MagicMock()
    client.base_url = "https://llm.example/v1"
    client.chat.completions.create.side_effect = list(responses)
    return client


async def _collect(client: Any, cancel_event: Event | None = None) -> list[Any]:
    return [
        event
        async for event in stream_round(
            client, cancel_event, model="gpt-5.5", messages=[], stream=False
        )
    ]


class StreamRoundTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.multiple(
            chat_round_stream, DRAFT_FLUSH_SECONDS=0, PROGRESS_REFRESH_SECONDS=0
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_text_arrives_as_drafts_and_the_answer_joins_it(self) -> None:
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13)
        client = _client(
            iter([_chunk("Here "), _chunk("are "), _chunk("runs."), _chunk(usage=usage)])
        )

        events = await _collect(client)

        drafts = [e.text for e in events if isinstance(e, RoundDraft)]
        self.assertEqual("".join(drafts), "Here are runs.")
        self.assertGreater(len(drafts), 1)
        answer = events[-1]
        self.assertIsInstance(answer, RoundAnswer)
        message = answer.completion.choices[0].message
        self.assertEqual(message.content, "Here are runs.")
        self.assertIsNone(message.tool_calls)
        self.assertIs(answer.completion.usage, usage)
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertTrue(kwargs["stream"])
        self.assertEqual(kwargs["stream_options"], {"include_usage": True})

    async def test_a_tool_call_in_pieces_becomes_one_call_with_progress(self) -> None:
        arguments = json.dumps(
            {
                "workflow": {
                    "name": "Lead intake",
                    "nodes": [
                        {"id": "a", "type": "textInput", "data": {"label": "start"}},
                        {"id": "b", "type": "output", "data": {"label": "result"}},
                    ],
                    "edges": [],
                }
            }
        )
        cut = arguments.index('{"id": "b"')
        client = _client(
            iter(
                [
                    _chunk(calls=[{"index": 0, "id": "call_1", "name": "save_workflow"}]),
                    _chunk(calls=[{"index": 0, "arguments": arguments[:cut]}]),
                    _chunk(calls=[{"index": 0, "arguments": arguments[cut:]}], finish="tool_calls"),
                ]
            )
        )

        events = await _collect(client)

        progress = [e.message for e in events if isinstance(e, RoundProgress)]
        self.assertEqual(
            progress,
            [
                "Writing the workflow",
                'Writing "Lead intake" · 1 node (start)',
                'Writing "Lead intake" · 2 nodes (start, result)',
            ],
        )
        self.assertFalse([e for e in events if isinstance(e, RoundDraft)])
        calls = events[-1].completion.choices[0].message.tool_calls
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].id, "call_1")
        self.assertEqual(calls[0].function.name, "save_workflow")
        self.assertEqual(json.loads(calls[0].function.arguments)["workflow"]["name"], "Lead intake")

    async def test_calls_without_an_index_are_told_apart_by_id(self) -> None:
        client = _client(
            iter(
                [
                    _chunk(calls=[{"id": "c1", "name": "list_workflows", "arguments": "{}"}]),
                    _chunk(calls=[{"id": "c2", "name": "get_teams", "arguments": "{}"}]),
                ]
            )
        )

        events = await _collect(client)

        calls = events[-1].completion.choices[0].message.tool_calls
        self.assertEqual([c.id for c in calls], ["c1", "c2"])
        self.assertEqual([c.function.name for c in calls], ["list_workflows", "get_teams"])

    async def test_a_whole_answer_passes_through(self) -> None:
        whole = MagicMock(choices=[MagicMock(message=MagicMock(content="ok", tool_calls=None))])
        client = _client(whole)

        events = await _collect(client)

        self.assertEqual(len(events), 1)
        self.assertIs(events[0].completion, whole)

    async def test_an_empty_stream_asks_again_without_streaming(self) -> None:
        whole = MagicMock(choices=[MagicMock(message=MagicMock(content="ok", tool_calls=None))])
        client = _client(iter([]), whole)

        events = await _collect(client)

        self.assertIs(events[-1].completion, whole)
        second = client.chat.completions.create.call_args_list[1].kwargs
        self.assertFalse(second["stream"])

    async def test_a_cancel_mid_stream_answers_nothing(self) -> None:
        cancel_event = Event()

        def chunks() -> Any:
            yield _chunk("Half")
            cancel_event.set()
            yield _chunk(" an answer")

        events = await _collect(_client(chunks()), cancel_event)

        self.assertIsInstance(events[-1], RoundAnswer)
        self.assertIsNone(events[-1].completion)

    async def test_a_provider_error_is_raised(self) -> None:
        client = _client(RuntimeError("rate limited"))

        with self.assertRaisesRegex(RuntimeError, "rate limited"):
            await _collect(client)

    async def test_complete_round_reports_the_text_so_far(self) -> None:
        seen: list[str] = []
        client = _client(iter([_chunk('{"name": "A",'), _chunk(' "nodes": []}')]))

        completion = await complete_round(
            client, None, on_text=seen.append, model="gpt-5.5", messages=[]
        )

        self.assertEqual(completion.choices[0].message.content, '{"name": "A", "nodes": []}')
        self.assertEqual(seen[-1], '{"name": "A", "nodes": []}')


def _model_request() -> httpx.Request:
    return httpx.Request("POST", "https://llm.example/v1/chat/completions")


def _stream_rejection() -> APIError:
    message = (
        "Streaming response failed: [400001] The request is invalid: the upstream "
        "model service rejected the request."
    )
    return APIError(message, _model_request(), body={"message": message})


def _http_failure() -> APIStatusError:
    request = _model_request()
    return APIStatusError(
        "bad gateway",
        response=httpx.Response(502, request=request),
        body=None,
    )


class ModelRoundRetryTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.object(chat_round_stream, "_pause_for_retry", return_value=False)
        self.pause = patcher.start()
        self.addCleanup(patcher.stop)

    async def test_a_stream_rejection_is_retried_until_the_model_answers(self) -> None:
        client = _client(_stream_rejection(), _stream_rejection(), iter([_chunk("ok")]))

        events = await _collect(client)

        self.assertEqual(client.chat.completions.create.call_count, 3)
        self.assertEqual(self.pause.call_count, 2)
        self.assertEqual(
            [event.message for event in events if isinstance(event, RoundProgress)],
            [retry_step_message(2), retry_step_message(3), ""],
        )
        self.assertEqual(events[-1].completion.choices[0].message.content, "ok")

    async def test_an_http_failure_is_retried_until_the_model_answers(self) -> None:
        client = _client(_http_failure(), iter([_chunk("ok")]))

        events = await _collect(client)

        self.assertEqual(client.chat.completions.create.call_count, 2)
        self.assertEqual(self.pause.call_count, 1)
        self.assertEqual(events[-1].completion.choices[0].message.content, "ok")

    async def test_ten_failures_surface_the_last_error(self) -> None:
        client = _client(*([_stream_rejection()] * 10))
        seen: list[Any] = []

        with self.assertRaisesRegex(APIError, "400001"):
            async for event in stream_round(
                client, None, model="gpt-5.5", messages=[], stream=False
            ):
                seen.append(event)

        self.assertEqual(client.chat.completions.create.call_count, 10)
        self.assertEqual(self.pause.call_count, 9)
        self.assertEqual(
            [event.message for event in seen if isinstance(event, RoundProgress)],
            [retry_step_message(step) for step in range(2, 11)],
        )

    async def test_a_request_that_ran_out_of_time_is_tried_only_once_more(self) -> None:
        request = _model_request()
        read_timeout = APITimeoutError(request=request)
        read_timeout.__cause__ = httpx.ReadTimeout("slow", request=request)
        gateway = APIStatusError("slow", response=httpx.Response(524, request=request), body=None)
        for failure in (read_timeout, httpx.ReadTimeout("slow", request=request), gateway):
            with self.subTest(type(failure).__name__):
                self.pause.reset_mock()
                client = _client(failure, failure, iter([_chunk("too late")]))

                with self.assertRaises(type(failure)):
                    await _collect(client)

                self.assertEqual(client.chat.completions.create.call_count, 2)
                self.assertEqual(self.pause.call_count, 1)

    async def test_a_connection_that_could_not_open_keeps_all_attempts(self) -> None:
        request = _model_request()
        refused = APITimeoutError(request=request)
        refused.__cause__ = httpx.ConnectTimeout("no route", request=request)
        client = _client(refused, refused, iter([_chunk("ok")]))

        events = await _collect(client)

        self.assertEqual(events[-1].completion.choices[0].message.content, "ok")

    async def test_a_stream_error_after_text_is_not_retried(self) -> None:
        def chunks() -> Any:
            yield _chunk("Half")
            raise _stream_rejection()

        client = _client(chunks())

        with self.assertRaises(APIError):
            await _collect(client)

        self.assertEqual(client.chat.completions.create.call_count, 1)
        self.assertEqual(self.pause.call_count, 0)

    async def test_a_context_overflow_is_not_retried(self) -> None:
        overflow = APIError(
            "This model's maximum context length is 128000 tokens, but your messages exceed it",
            _model_request(),
            body=None,
        )
        client = _client(overflow)

        with self.assertRaises(APIError):
            await _collect(client)

        self.assertEqual(client.chat.completions.create.call_count, 1)
        self.assertEqual(self.pause.call_count, 0)

    async def test_a_cancel_during_the_retry_wait_stops_without_another_attempt(self) -> None:
        cancel_event = Event()

        def pause(_stop: Event, cancel: Event | None) -> bool:
            self.assertIs(cancel, cancel_event)
            cancel_event.set()
            return True

        self.pause.side_effect = pause
        client = _client(_stream_rejection(), iter([_chunk("should not run")]))

        events = await _collect(client, cancel_event)

        self.assertEqual(client.chat.completions.create.call_count, 1)
        self.assertIsNone(events[-1].completion)

    def test_the_budget_is_ten_attempts_three_seconds_apart(self) -> None:
        self.assertEqual(chat_round_stream.MODEL_ROUND_ATTEMPTS, 10)
        self.assertEqual(chat_round_stream.MODEL_ROUND_RETRY_SECONDS, 3)
