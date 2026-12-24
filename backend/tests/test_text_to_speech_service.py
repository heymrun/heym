import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.services import text_to_speech_service as tts
from app.services import text_to_speech_worker as worker


class ChoiceTests(unittest.TestCase):
    def test_blank_choices_fall_back_to_the_defaults(self) -> None:
        for raw in ("", None, "  "):
            self.assertEqual(tts.parse_language(raw), "auto")
            self.assertEqual(tts.parse_voice(raw), "F1")
            self.assertEqual(tts.parse_format(raw), "mp3")

    def test_choices_ignore_case_and_spaces(self) -> None:
        self.assertEqual(tts.parse_language(" TR "), "tr")
        self.assertEqual(tts.parse_voice("m3"), "M3")
        self.assertEqual(tts.parse_format("WAV"), "wav")

    def test_unknown_choices_are_rejected(self) -> None:
        for parse, raw in (
            (tts.parse_language, "zh"),
            (tts.parse_voice, "../F1"),
            (tts.parse_format, "ogg"),
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse(raw)

    def test_only_a_prefixed_voice_setting_is_built_in(self) -> None:
        self.assertEqual(tts.built_in_voice("heym:M2"), "M2")
        for raw in (None, "", "XrExE9yKIg1WjnnlVkGX", "M2"):
            self.assertIsNone(tts.built_in_voice(raw))
        with self.assertRaises(ValueError):
            tts.built_in_voice("heym:nobody")


class ModelResolutionTests(unittest.TestCase):
    def test_a_directory_without_the_license_is_not_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partial, complete = Path(tmp) / "partial", Path(tmp) / "complete"
            (partial / "onnx").mkdir(parents=True)
            complete.mkdir()
            (complete / "LICENSE").write_text("license")
            with patch.object(tts, "MODEL_DIRS", (partial, complete)):
                self.assertEqual(tts.resolve_model(), complete)
            with patch.object(tts, "MODEL_DIRS", (partial,)):
                with self.assertRaises(ValueError) as raised:
                    tts.resolve_model()
        self.assertIn("ships with Heym", str(raised.exception))


class TextToAudioTests(unittest.TestCase):
    def _run(
        self,
        text: str,
        payload: object = None,
        *,
        returncode: int = 0,
        stderr: bytes = b"",
        **options: str,
    ) -> tuple[tts.TtsResult, dict]:
        """Speak with the model lookup and the child process stubbed out."""
        seen: dict = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["text"] = Path(cmd[3]).read_text(encoding="utf-8")
            self.assertEqual(kwargs["timeout"], tts.TIMEOUT_SECONDS)
            if payload is not None:
                Path(cmd[8]).write_bytes(b"audio")
                Path(cmd[9]).write_text(json.dumps(payload), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, returncode, stdout=b"", stderr=stderr)

        with (
            patch.object(tts, "resolve_model", return_value=Path("/models/tts")),
            patch.object(tts.subprocess, "run", side_effect=fake_run),
        ):
            return tts.text_to_audio(text, **options), seen

    def test_prepared_text_goes_to_the_worker_and_the_audio_comes_back(self) -> None:
        result, seen = self._run(
            "**Toplam** 1.250 TL",
            {"duration_seconds": 2.5},
            language="tr",
            voice="M1",
            audio_format="wav",
        )

        self.assertEqual(seen["text"], "Toplam binikiyüzelli TL")
        cmd = seen["cmd"]
        # -P keeps the services directory off the child's import path.
        self.assertEqual(cmd[:2], [sys.executable, "-P"])
        self.assertEqual(Path(cmd[2]).name, "text_to_speech_worker.py")
        self.assertEqual(cmd[4:7], ["/models/tts", "tr", "M1"])
        self.assertLessEqual(int(cmd[7]), tts.MAX_THREADS)
        self.assertEqual(Path(cmd[8]).name, "speech.wav")
        self.assertEqual(
            result,
            tts.TtsResult(
                content=b"audio",
                mime_type="audio/wav",
                audio_format="wav",
                language="tr",
                voice="M1",
                duration_seconds=2.5,
            ),
        )

    def test_auto_reports_the_detected_language(self) -> None:
        text = "The meeting starts tomorrow at three in the afternoon."
        result, seen = self._run(text, {"duration_seconds": 1})
        self.assertEqual((result.language, seen["cmd"][5]), ("en", "en"))

    def test_empty_and_overlong_texts_are_rejected_before_the_model_is_looked_up(self) -> None:
        with patch.object(tts, "resolve_model") as resolve:
            for text in ("", " \n ", "a" * (tts.MAX_TEXT_CHARS + 1)):
                with self.assertRaises(ValueError):
                    tts.text_to_audio(text)
        resolve.assert_not_called()

    def test_worker_errors_and_crashes_are_reported(self) -> None:
        with self.assertRaises(ValueError) as raised:
            self._run("Hello", {"error": "the text has no words to say"}, returncode=1)
        self.assertEqual(str(raised.exception), "Text to speech: the text has no words to say")
        with self.assertRaises(ValueError) as raised:
            self._run("Hello", returncode=1, stderr=b"RuntimeError: onnx failed")
        self.assertIn("onnx failed", str(raised.exception))
        with self.assertRaises(ValueError) as raised:
            self._run("Hello", returncode=-9)
        self.assertIn("exit code -9", str(raised.exception))


class StreamSpeechTests(unittest.IsolatedAsyncioTestCase):
    def _patched(self, tmp: str, script: str):
        path = Path(tmp) / "worker.py"
        path.write_text(script, encoding="utf-8")
        return (
            patch.object(tts, "_WORKER_PATH", path),
            patch.object(tts, "resolve_model", return_value=Path("/models/tts")),
        )

    async def test_bytes_arrive_as_the_worker_writes_them(self) -> None:
        script = "import sys; assert sys.argv[6] == '-'; sys.stdout.write(sys.argv[4])"
        with tempfile.TemporaryDirectory() as tmp:
            worker_path, model = self._patched(tmp, script)
            with worker_path, model:
                chunks = [chunk async for chunk in tts.stream_speech("Hello", "en", "F2")]
        self.assertEqual(b"".join(chunks), b"F2")

    async def test_the_worker_is_stopped_when_the_listener_leaves(self) -> None:
        script = "import sys, time; print('x', flush=True); time.sleep(60)"
        started: list = []
        create = asyncio.create_subprocess_exec

        async def spy(*args, **kwargs):
            started.append(await create(*args, **kwargs))
            return started[0]

        with tempfile.TemporaryDirectory() as tmp:
            worker_path, model = self._patched(tmp, script)
            with worker_path, model, patch.object(asyncio, "create_subprocess_exec", spy):
                stream = tts.stream_speech("Hello", "en", "F1")
                await anext(stream)
                await stream.aclose()
        self.assertEqual(started[0].returncode, -9)


class WorkerSplitTests(unittest.TestCase):
    def test_lines_stay_apart_and_sentences_are_packed(self) -> None:
        self.assertEqual(
            worker.split_text("Title\nOne two. Three four. Five six.", 20),
            ["Title", "One two. Three four.", "Five six."],
        )

    def test_a_sentence_without_punctuation_is_cut_at_words(self) -> None:
        text = "kelime " * 200
        chunks = worker.split_text(text, 280)
        self.assertLessEqual(max(map(len, chunks)), 280)
        self.assertEqual(" ".join(chunks).split(), text.split())

    def test_text_without_spaces_is_cut_too(self) -> None:
        japanese = "これは長い文です。" * 30 + "あ" * 250
        chunks = worker.split_text(japanese, worker.chunk_limit(japanese))
        self.assertLessEqual(max(map(len, chunks)), 100)
        self.assertEqual("".join(chunks).replace(" ", ""), japanese)

    def test_a_chunk_the_model_finds_too_long_is_said_in_halves(self) -> None:
        said: list[str] = []

        def say(text: str) -> str:
            if len(text) > 30:
                raise RuntimeError("too long")
            said.append(text)
            return text

        text = "1 2 3 4 5 6 7 8 9 0 " * 5
        self.assertEqual(worker.speak(say, text.strip()), said)
        self.assertEqual(" ".join(said).split(), text.split())

    def test_a_model_that_always_fails_raises(self) -> None:
        def say(_text: str) -> None:
            raise RuntimeError("broken")

        with self.assertRaises(RuntimeError):
            worker.speak(say, "some words that are never said by a broken model")

    def test_unsupported_characters_are_spelled_or_dropped(self) -> None:
        spoken = worker.speakable("₺5 \u200d ok", lambda text: [c for c in text if c == "\u200d"])
        self.assertEqual(spoken, "lira 5 ok")


class WorkerSynthesizeTests(unittest.TestCase):
    """Runs the audio encoding for real, with a stand-in for the model."""

    def _speak(self, text: str, audio: str, tmp: str, stdout=None) -> tuple[int, dict, list]:
        import numpy

        said: list = []

        class FakeTTS:
            sample_rate = 44100
            model = SimpleNamespace(
                text_processor=SimpleNamespace(validate_text=lambda _text: (True, []))
            )

            def __init__(self, **options: object) -> None:
                said.append(options)

            def get_voice_style(self, name: str) -> str:
                return name

            def synthesize(self, chunk: str, **options: object) -> tuple:
                said.append((chunk, options))
                return numpy.zeros((1, 22050), dtype=numpy.float32), None

        text_path, result_path = Path(tmp) / "in.txt", Path(tmp) / "result.json"
        text_path.write_text(text, encoding="utf-8")
        argv = [str(text_path), "/models/tts", "", "F1", "2", audio, str(result_path)]
        with patch.dict(sys.modules, {"supertonic": SimpleNamespace(TTS=FakeTTS)}):
            with patch.object(worker.sys, "stdout", stdout or sys.stdout):
                code = worker.main(argv)
        return code, json.loads(result_path.read_text(encoding="utf-8")), said

    def test_the_file_holds_all_lines_and_says_that_a_machine_made_it(self) -> None:
        import soundfile

        for suffix in ("mp3", "wav"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                audio = str(Path(tmp) / f"speech.{suffix}")
                code, payload, said = self._speak("One.\n***\nTwo.", audio, tmp)
                with soundfile.SoundFile(audio) as handle:
                    self.assertEqual(handle.format, suffix.upper())
                    self.assertAlmostEqual(handle.frames / handle.samplerate, 1.3, delta=0.1)
                    self.assertEqual(handle.comment, "AI-generated speech")
                self.assertEqual((code, payload), (0, {"duration_seconds": 1.3}))
                # The model never goes online, and an unknown language is told as such.
                self.assertFalse(said[0]["auto_download"])
                self.assertEqual([entry[0] for entry in said[1:]], ["One.", "Two."])
                self.assertEqual(said[1][1]["lang"], "na")

    def test_a_stream_is_a_playable_mp3(self) -> None:
        import io

        import soundfile

        stdout = SimpleNamespace(buffer=io.BytesIO())
        with tempfile.TemporaryDirectory() as tmp:
            code, _, _ = self._speak("One.\nTwo.", worker.STREAM, tmp, stdout)
        data, rate = soundfile.read(io.BytesIO(stdout.buffer.getvalue()))
        self.assertEqual(code, 0)
        self.assertAlmostEqual(len(data) / rate, 1.3, delta=0.1)

    def test_a_text_without_words_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, payload, _ = self._speak("...\n!!!", str(Path(tmp) / "speech.mp3"), tmp)
        self.assertEqual((code, payload), (1, {"error": "the text has no words to say"}))


if __name__ == "__main__":
    unittest.main()
