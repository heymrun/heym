import unittest
from typing import Any
from unittest.mock import MagicMock


def _make_messages(n_middle: int = 3) -> list[dict[str, Any]]:
    """Build [system, user, <n_middle assistant/tool pairs>, user_last]."""
    msgs: list[dict[str, Any]] = [
        {"role": "system", "content": "You are a helpful agent."},
        {"role": "user", "content": "Do the task."},
    ]
    for i in range(n_middle):
        msgs.append({"role": "assistant", "content": f"Calling tool {i}", "tool_calls": []})
        msgs.append({"role": "tool", "content": f"Tool result {i}", "tool_call_id": f"tc_{i}"})
    msgs.append({"role": "user", "content": "Continue from here."})
    return msgs


class TestEstimateTokens(unittest.TestCase):
    def test_empty(self) -> None:
        from app.services.context_compressor import _estimate_tokens

        self.assertEqual(_estimate_tokens([]), 0)

    def test_single_short_message(self) -> None:
        from app.services.context_compressor import _estimate_tokens

        msgs = [{"role": "user", "content": "hi"}]
        tokens = _estimate_tokens(msgs)
        self.assertGreater(tokens, 0)

    def test_longer_messages_yield_more_tokens(self) -> None:
        from app.services.context_compressor import _estimate_tokens

        short = [{"role": "user", "content": "hi"}]
        long = [{"role": "user", "content": "hi " * 500}]
        self.assertGreater(_estimate_tokens(long), _estimate_tokens(short))

    def test_attached_image_is_not_counted_by_its_base64_length(self) -> None:
        from app.services.context_compressor import _estimate_tokens

        data_url = "data:image/png;base64," + "A" * 700_000
        parts = (
            {"type": "image_url", "image_url": {"url": data_url}},
            {"type": "input_image", "image_url": data_url},
        )
        for part in parts:
            with self.subTest(part=part["type"]):
                msgs = [{"role": "user", "content": [{"type": "text", "text": "hi"}, part]}]
                tokens = _estimate_tokens(msgs)
                self.assertGreater(tokens, 1_000)
                self.assertLess(tokens, 3_000)


class TestWorthwhileCompression(unittest.IsolatedAsyncioTestCase):
    """A system prompt that fills the threshold alone must not cost a model call every round."""

    async def _compress(self, system_chars: int, tool_chars: int) -> tuple[Any, MagicMock]:
        from app.services.context_compressor import maybe_compress_messages

        messages = [
            {"role": "system", "content": "s" * system_chars},
            {"role": "user", "content": "Edit it."},
            *(
                {"role": "tool", "content": "r" * tool_chars, "tool_call_id": f"c{index}"}
                for index in range(3)
            ),
            {"role": "user", "content": "Go on."},
        ]
        client = MagicMock()
        answer = client.chat.completions.create.return_value
        answer.choices[0].message.content = "Summary"
        _, info = await maybe_compress_messages(
            messages, model="gpt-4o", client=client, context_limit_tokens=128_000
        )
        return info, client.chat.completions.create

    async def test_a_few_short_results_behind_a_long_prompt_stay(self) -> None:
        info, model_call = await self._compress(system_chars=420_000, tool_chars=2_000)

        self.assertIsNone(info)
        model_call.assert_not_called()

    async def test_large_results_are_compressed(self) -> None:
        info, _ = await self._compress(system_chars=420_000, tool_chars=12_000)

        self.assertEqual(info["messages_compressed"], 3)

    async def test_a_full_window_is_compressed_whatever_it_frees(self) -> None:
        info, _ = await self._compress(system_chars=520_000, tool_chars=2_000)

        self.assertIsNotNone(info)


class TestGetContextLimit(unittest.TestCase):
    def test_minimax_m4_uses_million_token_window_without_provider_lookup(self) -> None:
        from app.services.context_compressor import get_context_limit

        client = MagicMock()
        for model in ("MiniMax-M4", "opencode-go/minimax-m4"):
            with self.subTest(model=model):
                self.assertEqual(get_context_limit(model, client), 1_000_000)
        client.models.retrieve.assert_not_called()

    def test_known_model_skips_provider_api(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_client = MagicMock()
        result = get_context_limit("gpt-3.5-turbo", mock_client)
        self.assertEqual(result, 16_385)
        mock_client.models.retrieve.assert_not_called()

    def test_api_success_returns_api_value_for_unknown_model(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_model_info = MagicMock()
        mock_model_info.context_window = 200_000
        mock_client = MagicMock()
        mock_client.models.retrieve.return_value = mock_model_info
        result = get_context_limit("custom-provider-model-xyz", mock_client)
        self.assertEqual(result, 200_000)
        mock_client.models.retrieve.assert_called_once_with("custom-provider-model-xyz")

    def test_known_model_prefers_table_over_provider(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_model_info = MagicMock()
        mock_model_info.context_window = 999_999
        mock_client = MagicMock()
        mock_client.models.retrieve.return_value = mock_model_info
        result = get_context_limit("gpt-4o-2024-11-20", mock_client)
        self.assertEqual(result, 128_000)
        mock_client.models.retrieve.assert_not_called()

    def test_unknown_model_returns_default(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_client = MagicMock()
        mock_client.models.retrieve.side_effect = Exception("API error")
        result = get_context_limit("some-totally-unknown-model-xyz", mock_client)
        self.assertEqual(result, 200_000)

    def test_api_returns_non_int_falls_back_to_default(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_model_info = MagicMock()
        mock_model_info.context_window = None
        mock_client = MagicMock()
        mock_client.models.retrieve.return_value = mock_model_info
        result = get_context_limit("custom-provider-model-xyz", mock_client)
        self.assertEqual(result, 200_000)

    def test_gpt_5_family_uses_input_limits(self) -> None:
        from app.services.context_compressor import get_context_limit

        expected = {
            "gpt-5": 272_000,
            "gpt-5-mini": 272_000,
            "gpt-5-nano": 272_000,
            "gpt-5-chat-latest": 128_000,
            "gpt-5.1-chat-latest": 128_000,
            "gpt-5.4": 1_050_000,
            "gpt-5.4-mini": 272_000,
            "gpt-5.4-nano": 272_000,
            "gpt-5.5": 1_050_000,
            "gpt-5.6": 1_050_000,
        }
        for model, limit in expected.items():
            self.assertEqual(get_context_limit(model, MagicMock()), limit, model)

    def test_claude_4_6_and_later_use_the_1m_window(self) -> None:
        from app.services.context_compressor import get_context_limit

        expected = {
            "claude-opus-4-6": 1_000_000,
            "claude-opus-4-7": 1_000_000,
            "claude-opus-4-8": 1_000_000,
            "claude-sonnet-4-6": 1_000_000,
            "anthropic/claude-opus-4.6": 1_000_000,
            "anthropic/claude-opus-4.7": 1_000_000,
            "anthropic/claude-opus-4.8": 1_000_000,
            "anthropic/claude-sonnet-4.6": 1_000_000,
            "claude-opus-4-20250514": 200_000,
            "claude-opus-4-5-20251101": 200_000,
            "claude-sonnet-4-20250514": 200_000,
            "claude-sonnet-4-5-20250929": 200_000,
        }
        for model, limit in expected.items():
            self.assertEqual(get_context_limit(model, MagicMock()), limit, model)

    def test_gemini_deepseek_and_muse_ember_use_their_own_window(self) -> None:
        from app.services.context_compressor import get_context_limit

        expected = {
            "gemini-helium": 1_048_576,
            "~google/gemini-helium-latest": 1_048_576,
            "gemini-4-hydrogen": 1_048_576,
            "gemini-4-neon": 1_048_576,
            "gemini-4-carbon": 1_048_576,
            "gemini-4-argon": 1_048_576,
            "~google/gemini-neon-latest": 1_048_576,
            "~google/gemini-carbon-latest": 1_048_576,
            "gemini-pro-latest": 1_048_576,
            "gemini-flash-latest": 1_048_576,
            "gemini-flash-lite-latest": 1_048_576,
            "deepseek-v4-pro": 1_000_000,
            "deepseek-v4.1-flash": 1_000_000,
            "deepseek-v4.1-flash-fast": 1_000_000,
            "deepseek-flash": 1_000_000,
            "~deepseek/deepseek-pro-latest": 1_000_000,
            "deepseek-v4-flash-free": 200_000,
            "deepseek-v4.1-flash-free": 200_000,
            "muse-ember-1.0": 1_048_576,
            "meta/muse-ember-1.1": 1_048_576,
        }
        client = MagicMock()
        for model, limit in expected.items():
            with self.subTest(model=model):
                self.assertEqual(get_context_limit(model, client), limit)
        client.models.retrieve.assert_not_called()

    def test_deepseek_prover_is_not_taken_for_the_pro_alias(self) -> None:
        from app.services.context_compressor import get_context_limit

        client = MagicMock()
        client.models.retrieve.side_effect = Exception("API error")
        self.assertEqual(get_context_limit("deepseek/deepseek-prover-v2", client), 200_000)

    def test_models_below_the_default_keep_a_128k_window(self) -> None:
        """The default is above their real window, so they must not fall through to it."""
        from app.services.context_compressor import get_context_limit

        client = MagicMock()
        for model in (
            "gemini-nano-banana-3",
            "openai/gpt-oss-120b",
            "gpt-oss:20b",
            "deepseek/deepseek-v3.2",
            "deepseek-r1:7b",
            "deepseek-chat",
            "z-ai/glm-4.5-air",
            "glm-4.6v",
            "glm-4.7-flash",
            "meta/muse-glimmer-30b",
            "meta-llama/llama-3.3-70b-instruct",
            "llama3.1:8b",
            "google/gemma-3-27b-it",
            "gemma3:12b",
            "mistral-small-3.2-24b-instruct",
            "mistral-nemo",
            "ministral-3b-2512",
            "command-r-plus-08-2024",
            "amazon/nova-micro-v1",
            "qwen/qwen3-32b",
        ):
            with self.subTest(model=model):
                self.assertEqual(get_context_limit(model, client), 128_000)
        client.models.retrieve.assert_not_called()

    def test_gemini_model_matched_by_substring(self) -> None:
        from app.services.context_compressor import get_context_limit

        mock_client = MagicMock()
        result = get_context_limit("gemini-2.0-flash-001", mock_client)
        self.assertEqual(result, 1_048_576)
        mock_client.models.retrieve.assert_not_called()


class TestMaybeCompressMessages(unittest.IsolatedAsyncioTestCase):
    def _make_mock_client(self, summary: str = "Summary of tool results.") -> MagicMock:
        mock_choice = MagicMock()
        mock_choice.message.content = summary
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response
        return mock_client

    async def test_below_threshold_returns_unchanged(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=1)
        client = self._make_mock_client()
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=10_000_000
        )
        self.assertEqual(result, msgs)
        self.assertIsNone(info)
        client.chat.completions.create.assert_not_called()

    async def test_above_threshold_compresses(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client("Key findings: tool 0,1,2 ran successfully.")
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertIsNotNone(info)
        self.assertLess(len(result), len(msgs))

    async def test_system_preserved_after_compression(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client()
        result, _ = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[0]["content"], "You are a helpful agent.")

    async def test_first_user_preserved_after_compression(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client()
        result, _ = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        user_msgs = [m for m in result if m["role"] == "user"]
        self.assertEqual(user_msgs[0]["content"], "Do the task.")

    async def test_last_user_preserved_after_compression(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client()
        result, _ = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        user_msgs = [m for m in result if m["role"] == "user"]
        self.assertEqual(user_msgs[-1]["content"], "Continue from here.")

    async def test_compressed_message_is_assistant_role(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client("Summary here.")
        result, _ = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        # result: [system, user_first, assistant(compressed), …tail]
        self.assertEqual(result[2]["role"], "assistant")
        self.assertIn("[Context compressed", result[2]["content"])

    async def test_info_dict_has_expected_keys(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        client = self._make_mock_client()
        _, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertIsNotNone(info)
        assert info is not None
        for key in (
            "messages_compressed",
            "messages_before_count",
            "messages_after_count",
            "tokens_before",
            "tokens_after",
            "elapsed_ms",
        ):
            self.assertIn(key, info)

    async def test_too_few_messages_skips_compression(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = [
            {"role": "system", "content": "You are a helpful agent."},
            {"role": "user", "content": "Do the task."},
        ]
        client = self._make_mock_client()
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertEqual(result, msgs)
        self.assertIsNone(info)

    async def test_single_user_no_tail_skips_compression(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = [
            {"role": "system", "content": "System."},
            {"role": "user", "content": "Only user message."},
            {"role": "assistant", "content": "Assistant reply."},
        ]
        client = self._make_mock_client()
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertEqual(result, msgs)
        self.assertIsNone(info)

    async def test_single_turn_many_iterations_compresses(self) -> None:
        """Single user msg + many tool iterations must compress (common agent case)."""
        from app.services.context_compressor import _SINGLE_TURN_KEEP_TAIL, maybe_compress_messages

        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": "Agent."},
            {"role": "user", "content": "Do the task."},
        ]
        for i in range(6):
            msgs.append({"role": "assistant", "content": f"Tool call {i}", "tool_calls": []})
            msgs.append({"role": "tool", "content": f"Result {i}", "tool_call_id": f"tc_{i}"})

        client = self._make_mock_client("Tools 0-3 ran successfully.")
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        self.assertIsNotNone(info)
        assert info is not None
        # Anchors preserved
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[1]["role"], "user")
        # Compressed summary at index 2
        self.assertEqual(result[2]["role"], "assistant")
        self.assertIn("[Context compressed", result[2]["content"])
        # Total = system + user + compressed + tail
        self.assertEqual(len(result), 3 + _SINGLE_TURN_KEEP_TAIL)

    async def test_llm_failure_returns_original_messages(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        msgs = _make_messages(n_middle=3)
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = Exception("LLM error")
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=mock_client, context_limit_tokens=1
        )
        self.assertEqual(result, msgs)
        self.assertIsNone(info)

    async def test_messages_compressed_count_matches_middle(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        # n_middle=2 → 2 assistant + 2 tool = 4 middle messages
        msgs = _make_messages(n_middle=2)
        client = self._make_mock_client()
        _, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=client, context_limit_tokens=1
        )
        assert info is not None
        self.assertEqual(info["messages_compressed"], 4)

    async def test_hard_compresses_single_oversized_user_message(self) -> None:
        from app.services.context_compressor import hard_compress_messages

        msgs = [
            {"role": "system", "content": "System."},
            {"role": "user", "content": "large input " * 8000},
        ]
        client = self._make_mock_client("Compressed request summary.")

        result, info = await hard_compress_messages(
            msgs,
            model="gpt-4o",
            client=client,
            target_tokens=2_000,
        )

        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info["mode"], "hard")
        self.assertEqual(info["messages_compressed"], 1)
        self.assertEqual(result[0], msgs[0])
        self.assertEqual(result[1]["role"], "user")
        self.assertIn("Context hard-compressed", result[1]["content"])
        self.assertNotEqual(result[1]["content"], msgs[1]["content"])

    async def test_reasoning_model_summary_uses_max_completion_tokens(self) -> None:
        from app.services.context_compressor import hard_compress_messages, maybe_compress_messages

        client = self._make_mock_client("Compressed.")
        msgs = [
            {"role": "system", "content": "System."},
            {"role": "user", "content": "large input " * 8000},
        ]
        await hard_compress_messages(msgs, model="gpt-5", client=client, target_tokens=2_000)
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertNotIn("max_tokens", kwargs)
        self.assertIn("max_completion_tokens", kwargs)

        client = self._make_mock_client("Compressed.")
        agent_msgs = [
            {"role": "system", "content": "S"},
            {"role": "user", "content": "go"},
            *[{"role": "assistant", "content": "x " * 200} for _ in range(8)],
            {"role": "user", "content": "last"},
        ]
        await maybe_compress_messages(
            agent_msgs, model="gpt-5", client=client, context_limit_tokens=1
        )
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertNotIn("max_tokens", kwargs)
        self.assertEqual(kwargs["max_completion_tokens"], 1024 + 8_192)

    async def test_blank_summary_keeps_the_original_messages(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        for content in ("", "  \n", None):
            client = self._make_mock_client(content)
            msgs = _make_messages()
            result, info = await maybe_compress_messages(
                msgs, model="gpt-5", client=client, context_limit_tokens=1
            )
            client.chat.completions.create.assert_called_once()
            self.assertIs(result, msgs)
            self.assertIsNone(info)

    async def test_summary_calls_leave_room_for_reasoning(self) -> None:
        from app.services.context_compressor import hard_compress_messages

        msgs = [{"role": "user", "content": "large input " * 8000}]
        for model, effort in (("gpt-5", "low"), ("gpt-5-chat-latest", None)):
            client = self._make_mock_client("Compressed.")
            await hard_compress_messages(msgs, model=model, client=client, target_tokens=2_000)
            for call in client.chat.completions.create.call_args_list:
                self.assertGreaterEqual(call.kwargs["max_completion_tokens"], 256 + 8_192)
                self.assertEqual(call.kwargs.get("reasoning_effort"), effort)

        client = self._make_mock_client("Compressed.")
        await hard_compress_messages(msgs, model="gpt-4o", client=client, target_tokens=2_000)
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertLessEqual(kwargs["max_tokens"], 1024)
        self.assertNotIn("reasoning_effort", kwargs)

    async def test_hard_compression_falls_back_to_excerpt_when_llm_fails(self) -> None:
        from app.services.context_compressor import hard_compress_messages

        msgs = [
            {"role": "system", "content": "System."},
            {"role": "user", "content": "oversized " * 5000},
        ]
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = Exception("LLM error")

        result, info = await hard_compress_messages(
            msgs,
            model="gpt-4o",
            client=mock_client,
            target_tokens=2_000,
        )

        self.assertIsNotNone(info)
        self.assertEqual(result[1]["role"], "user")
        self.assertIn("Context hard-compressed", result[1]["content"])


class TestCompressionKeepsToolResultsWithTheirCall(unittest.IsolatedAsyncioTestCase):
    """The kept tail must never open on a tool result separated from its tool_calls."""

    @staticmethod
    def _client() -> MagicMock:
        choice = MagicMock()
        choice.message.content = "summary"
        client = MagicMock()
        client.chat.completions.create.return_value = MagicMock(choices=[choice])
        return client

    @staticmethod
    def _assistant(*ids: str) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": i, "type": "function", "function": {"name": "f", "arguments": "{}"}}
                for i in ids
            ],
        }

    @staticmethod
    def _tool(i: str) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": i, "content": "x" * 4000}

    @staticmethod
    def _orphans(messages: list[dict[str, Any]]) -> list[str]:
        declared: set[str] = set()
        orphans: list[str] = []
        for m in messages:
            if m.get("role") == "assistant":
                declared.update(tc["id"] for tc in m.get("tool_calls") or [])
            elif m.get("role") == "tool" and m.get("tool_call_id") not in declared:
                orphans.append(m["tool_call_id"])
        return orphans

    async def _compress(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from app.services.context_compressor import maybe_compress_messages

        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}, *history]
        result, info = await maybe_compress_messages(
            msgs, model="gpt-4o", client=self._client(), context_limit_tokens=1000
        )
        self.assertIsNotNone(info)
        return result

    async def test_a_cut_among_parallel_results_moves_to_the_next_call(self) -> None:
        a, t = self._assistant, self._tool
        result = await self._compress([a("a", "b"), t("a"), t("b"), a("c", "d"), t("c"), t("d")])
        self.assertEqual(self._orphans(result), [])
        self.assertEqual(result[3]["tool_calls"][0]["id"], "c")

    async def test_results_running_to_the_end_keep_their_calling_message(self) -> None:
        a, t = self._assistant, self._tool
        result = await self._compress(
            [a("a"), t("a"), a("b", "c", "d", "e"), t("b"), t("c"), t("d"), t("e")]
        )
        self.assertEqual(self._orphans(result), [])
        self.assertEqual(result[3]["tool_calls"][0]["id"], "b")

    async def test_one_call_per_turn_keeps_the_last_four_messages(self) -> None:
        a, t = self._assistant, self._tool
        history = [a("a"), t("a"), a("b"), t("b"), a("c"), t("c")]
        result = await self._compress(history)
        self.assertEqual(result[3:], history[-4:])


class TestFitTextToTokenBudget(unittest.TestCase):
    def test_the_compressor_output_is_unchanged(self) -> None:
        from app.services.context_compressor import _fit_text_to_token_budget

        text = "alpha " * 3000 + "omega"
        # The formula _fit_text_to_token_budget used before it delegated to the helper.
        max_chars = 1000 * 4
        marker = "\n\n[... content omitted during hard context compression ...]\n\n"
        available = max(1, max_chars - len(marker))
        head_chars = max(1, int(available * 0.65))
        tail_chars = max(1, available - head_chars)
        expected = text[:head_chars].rstrip() + marker + text[-tail_chars:].lstrip()

        self.assertEqual(_fit_text_to_token_budget(text, 1000), expected)


if __name__ == "__main__":
    unittest.main()


class CompressionUsageTests(unittest.IsolatedAsyncioTestCase):
    """The summary call is a billed model call: its tokens count in the run's usage."""

    async def test_info_reports_the_summary_calls_usage(self) -> None:
        from app.services.context_compressor import maybe_compress_messages

        choice = MagicMock()
        choice.message.content = "Summary."
        client = MagicMock()
        client.chat.completions.create.return_value = MagicMock(
            choices=[choice], usage=MagicMock(prompt_tokens=900, completion_tokens=40)
        )

        _, info = await maybe_compress_messages(
            _make_messages(n_middle=3), model="gpt-4o", client=client, context_limit_tokens=1
        )

        assert info is not None
        self.assertEqual((info["prompt_tokens"], info["completion_tokens"]), (900, 40))

    async def test_the_agents_usage_includes_compression(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.db.models import CredentialType
        from app.services.llm_service import LLMService

        def turn(content: str | None, call_id: str | None) -> SimpleNamespace:
            tool_calls = (
                [
                    SimpleNamespace(
                        id=call_id,
                        type="function",
                        function=SimpleNamespace(name="lookup", arguments='{"q":"x"}'),
                    )
                ]
                if call_id
                else None
            )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))
                ],
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10),
            )

        turns = [turn(None, f"call-{i}") for i in range(4)] + [turn("done", None)]
        summaries: list[int] = []

        def create(**kwargs: object) -> SimpleNamespace:
            if kwargs.get("max_tokens") == 1024 and not kwargs.get("tools"):
                summaries.append(1)
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="Summary."))],
                    usage=SimpleNamespace(prompt_tokens=900, completion_tokens=40),
                )
            return turns.pop(0)

        client = SimpleNamespace(
            base_url="http://test",
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        )
        service = LLMService(CredentialType.openai, "test-key")
        with (
            patch.object(service, "_get_client", return_value=(client, "Test")),
            patch("app.services.context_compressor.get_context_limit", return_value=1),
        ):
            result = await service.execute_with_tools(
                model="gpt-4o",
                system_instruction="sys",
                user_message="go",
                tools=[{"name": "lookup", "parameters": {"type": "object"}}],
                tool_executor=lambda *_args: {"rows": "x" * 400},
            )

        self.assertTrue(summaries)
        self.assertEqual(result["usage"]["prompt_tokens"], 5 * 100 + 900 * len(summaries))
        self.assertEqual(result["usage"]["completion_tokens"], 5 * 10 + 40 * len(summaries))
