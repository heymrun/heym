import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.voice import (
    TtsRequest,
    _resolve_credential,
    synthesize,
    synthesize_stream,
    transcribe,
)
from app.db.models import CredentialType
from app.services.speech_to_text_service import SttResult
from app.services.text_to_speech_service import MAX_TEXT_CHARS, TtsResult


def _user(cred_id=None, voice_id="user_voice"):
    user = MagicMock()
    user.id = uuid.uuid4()
    user.tts_credential_id = cred_id
    user.tts_voice_id = voice_id
    return user


def _credential(ctype=CredentialType.elevenlabs):
    credential = MagicMock()
    credential.id = uuid.uuid4()
    credential.type = ctype
    credential.encrypted_config = "enc"
    return credential


class VoiceApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_resolve_credential_uses_user_default(self) -> None:
        cred_id = uuid.uuid4()
        user = _user(cred_id=cred_id)
        credential = _credential()
        db = AsyncMock()
        with (
            patch("app.api.voice.get_accessible_credential", AsyncMock(return_value=credential)),
            patch("app.api.voice.decrypt_config", return_value={"api_key": "sk"}),
        ):
            api_key, _ = await _resolve_credential(db, user, None)
        self.assertEqual(api_key, "sk")

    async def test_resolve_credential_404_when_none_selected(self) -> None:
        user = _user(cred_id=None)
        db = AsyncMock()
        with self.assertRaises(HTTPException) as ctx:
            await _resolve_credential(db, user, None)
        self.assertEqual(ctx.exception.status_code, 404)

    async def test_resolve_credential_rejects_wrong_type(self) -> None:
        user = _user(cred_id=uuid.uuid4())
        db = AsyncMock()
        with patch(
            "app.api.voice.get_accessible_credential",
            AsyncMock(return_value=_credential(CredentialType.openai)),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await _resolve_credential(db, user, None)
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_synthesize_returns_audio(self) -> None:
        user = _user(cred_id=uuid.uuid4(), voice_id="v1")
        db = AsyncMock()
        with (
            patch(
                "app.api.voice._resolve_credential",
                AsyncMock(return_value=("sk", _credential())),
            ),
            patch("app.api.voice.text_to_speech", AsyncMock(return_value=b"AUDIO")),
        ):
            response = await synthesize(TtsRequest(text="hi"), current_user=user, db=db)
        self.assertEqual(response.body, b"AUDIO")
        self.assertEqual(response.media_type, "audio/mpeg")

    async def test_synthesize_400_when_no_voice(self) -> None:
        user = _user(cred_id=uuid.uuid4(), voice_id=None)
        db = AsyncMock()
        with patch(
            "app.api.voice._resolve_credential",
            AsyncMock(return_value=("sk", _credential())),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await synthesize(TtsRequest(text="hi"), current_user=user, db=db)
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_synthesize_stream_returns_audio_stream(self) -> None:
        user = _user(cred_id=uuid.uuid4(), voice_id="v1")
        db = AsyncMock()

        async def fake_stream(*_args, **_kwargs):
            yield b"a"
            yield b"b"

        with (
            patch(
                "app.api.voice._resolve_credential",
                AsyncMock(return_value=("sk", _credential())),
            ),
            patch("app.api.voice.stream_text_to_speech", fake_stream),
        ):
            response = await synthesize_stream(
                text="hi", voice_id=None, credential_id=None, current_user=user, db=db
            )
        self.assertEqual(response.media_type, "audio/mpeg")
        chunks = [chunk async for chunk in response.body_iterator]
        self.assertEqual(chunks, [b"a", b"b"])

    async def test_synthesize_stream_400_when_no_voice(self) -> None:
        user = _user(cred_id=uuid.uuid4(), voice_id=None)
        db = AsyncMock()
        with patch(
            "app.api.voice._resolve_credential",
            AsyncMock(return_value=("sk", _credential())),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await synthesize_stream(
                    text="hi", voice_id=None, credential_id=None, current_user=user, db=db
                )
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_transcribe_returns_text(self) -> None:
        user = _user(cred_id=uuid.uuid4())
        db = AsyncMock()
        upload = MagicMock()
        upload.filename = "a.webm"
        upload.content_type = "audio/webm"
        upload.read = AsyncMock(return_value=b"AUDIO")
        with (
            patch(
                "app.api.voice._resolve_credential",
                AsyncMock(return_value=("sk", _credential())),
            ),
            patch(
                "app.api.voice.speech_to_text",
                AsyncMock(return_value={"text": "hello", "language_code": "en"}),
            ),
        ):
            result = await transcribe(file=upload, credential_id=None, current_user=user, db=db)
        self.assertEqual(result, {"text": "hello", "language_code": "en"})


class BuiltInVoiceTests(unittest.IsolatedAsyncioTestCase):
    """A voice id with the ``heym:`` prefix is spoken here, without ElevenLabs."""

    def setUp(self) -> None:
        patcher = patch("app.api.voice._resolve_credential", AsyncMock())
        self.resolve = patcher.start()
        self.addCleanup(patcher.stop)

    async def test_synthesize_uses_the_chosen_voice(self) -> None:
        speech = TtsResult(b"AUDIO", "audio/mpeg", "mp3", "en", "M2", 1.0)
        with patch(
            "app.api.voice.text_to_speech_service.text_to_audio", return_value=speech
        ) as speak:
            response = await synthesize(
                TtsRequest(text="hi"), current_user=_user(voice_id="heym:M2"), db=AsyncMock()
            )
        speak.assert_called_once_with("hi", voice="M2")
        self.assertEqual((response.body, response.media_type), (b"AUDIO", "audio/mpeg"))
        self.resolve.assert_not_awaited()

    async def test_stream_detects_the_language_of_the_text(self) -> None:
        seen: list = []

        async def fake_stream(*args):
            seen.append(args)
            yield b"a"
            yield b"b"

        with patch("app.api.voice.text_to_speech_service.stream_speech", fake_stream):
            response = await synthesize_stream(
                text="Die Besprechung beginnt morgen um 1.500 Uhr im großen Saal.",
                voice_id=None,
                credential_id=None,
                current_user=_user(voice_id="heym:F1"),
                db=AsyncMock(),
            )
            chunks = [chunk async for chunk in response.body_iterator]
        self.assertEqual(chunks, [b"a", b"b"])
        self.assertEqual(
            seen,
            [
                (
                    "Die Besprechung beginnt morgen um eintausendfünfhundert Uhr im großen Saal.",
                    "de",
                    "F1",
                )
            ],
        )
        self.resolve.assert_not_awaited()

    async def test_text_problems_are_400_and_engine_problems_502(self) -> None:
        cases = (
            ("hi", "heym:nobody", None, 400),
            ("a" * (MAX_TEXT_CHARS + 1), "heym:F1", None, 400),
            ("hi", "heym:F1", ValueError("model missing"), 502),
        )
        for text, voice_id, failure, expected in cases:
            with (
                self.subTest(voice_id=voice_id, expected=expected),
                patch("app.api.voice.text_to_speech_service.text_to_audio", side_effect=failure),
                self.assertRaises(HTTPException) as raised,
            ):
                await synthesize(
                    TtsRequest(text=text), current_user=_user(voice_id=voice_id), db=AsyncMock()
                )
            self.assertEqual(raised.exception.status_code, expected)

    async def test_transcribe_stays_on_this_instance(self) -> None:
        upload = MagicMock(filename="audio.wav", content_type="audio/wav")
        upload.read = AsyncMock(side_effect=[b"RIFF", b""])
        heard = SttResult(text="merhaba", language="tr", duration_seconds=1.0, segments=[])
        with (
            patch(
                "app.api.voice.speech_to_text_service.audio_to_text", return_value=heard
            ) as local,
            patch("app.api.voice.speech_to_text", AsyncMock()) as remote,
        ):
            result = await transcribe(
                file=upload,
                credential_id=None,
                current_user=_user(voice_id="heym:F1"),
                db=AsyncMock(),
            )
        self.assertEqual(result, {"text": "merhaba", "language_code": "tr"})
        local.assert_called_once_with(b"RIFF", filename="audio.wav")
        remote.assert_not_awaited()

    async def test_an_explicit_credential_still_means_elevenlabs(self) -> None:
        self.resolve.return_value = ("sk", _credential())
        with patch("app.api.voice.text_to_speech", AsyncMock(return_value=b"EL")) as remote:
            response = await synthesize(
                TtsRequest(text="hi", voice_id="v1", credential_id=uuid.uuid4()),
                current_user=_user(voice_id="heym:F1"),
                db=AsyncMock(),
            )
        self.assertEqual(response.body, b"EL")
        remote.assert_awaited_once_with("sk", "hi", "v1")
