import unittest

from app.services.prompt_suite_history import HistoryCasePreview, trace_to_case


class TraceToCaseTests(unittest.TestCase):
    def test_preserves_recorded_text(self) -> None:
        request = {"messages": [
            {"role": "system", "content": "Instructions"},
            {"role": "user", "content": "old"},
            {"role": "user", "content": "  أين طلبي؟  "},
        ]}
        self.assertEqual(
            trace_to_case(request, {"text": "  shipped  "}),
            HistoryCasePreview("  أين طلبي؟  ", "  shipped  ", False),
        )

    def test_flags_recorded_tool_calls_and_metrics(self) -> None:
        request = {"messages": [{"role": "user", "content": "hello"}]}
        for extra in ({"tool_calls": [{"name": "lookup"}]}, {"tool_metrics": {"count": 1}}):
            with self.subTest(extra=extra):
                self.assertEqual(
                    trace_to_case(request, {"text": "answer", **extra}),
                    HistoryCasePreview("hello", "answer", True),
                )

    def test_skips_errors_and_cancellation(self) -> None:
        request = {"messages": [{"role": "user", "content": "hello"}]}
        self.assertIsNone(trace_to_case(request, {"text": "partial"}, error="failed"))
        self.assertIsNone(trace_to_case(request, {"text": "partial", "error": "failed"}))
        self.assertIsNone(trace_to_case(request, {"text": "partial", "cancelled": True}))

    def test_skips_missing_or_unsupported_text(self) -> None:
        self.assertIsNone(trace_to_case(None, {"text": "answer"}))
        self.assertIsNone(trace_to_case({"messages": []}, {"text": "answer"}))
        request = {"messages": [{"role": "user", "content": "hello"}]}
        self.assertIsNone(trace_to_case(request, None))
        self.assertIsNone(trace_to_case(request, {"text": " "}))
        multimodal = {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}
        self.assertIsNone(trace_to_case(multimodal, {"text": "answer"}))
