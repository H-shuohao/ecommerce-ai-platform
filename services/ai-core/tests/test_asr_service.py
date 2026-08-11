import json
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

from app.schemas.live_clips import TranscriptSegment
from services.asr_service import (
    ASRService,
    ASRTranscriptionError,
    ASRUnavailableError,
    DisabledASRProvider,
    OpenAICompatibleASRProvider,
    VolcengineTurboASRProvider,
)
from services.media_storage_service import MediaStorageService


class FakeFFmpeg:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, Path]] = []

    def extract_audio(self, source: Path, target: Path) -> None:
        self.calls.append((source, target))
        target.write_bytes(b"RIFF-test-wave")


class RecordingProvider:
    def __init__(self) -> None:
        self.audio_existed = False
        self.language = ""

    async def transcribe(self, audio_path: Path, *, language: str):
        self.audio_existed = audio_path.is_file()
        self.language = language
        return [
            TranscriptSegment(
                start_seconds=0,
                end_seconds=2.5,
                text="自动识别的直播话术",
            )
        ]


class ASRServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.test_root = (
            Path(__file__).resolve().parents[1] / "data" / "test-asr-assets"
        )
        self.test_root.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        for path in self.test_root.rglob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)

    async def test_extracts_audio_transcribes_and_cleans_temporary_file(self):
        source = self.test_root / f"{uuid4().hex}.mp4"
        source.write_bytes(b"video")
        storage = MediaStorageService(
            self.test_root / f"storage-{uuid4().hex}",
            max_upload_mb=1,
        )
        ffmpeg = FakeFFmpeg()
        provider = RecordingProvider()
        service = ASRService(
            provider=provider,
            ffmpeg=ffmpeg,
            storage_service=storage,
        )

        result = await service.transcribe_video(source, language="zh")

        self.assertEqual(result[0].text, "自动识别的直播话术")
        self.assertTrue(provider.audio_existed)
        self.assertEqual(provider.language, "zh")
        self.assertEqual(len(ffmpeg.calls), 1)
        self.assertFalse(ffmpeg.calls[0][1].exists())

    async def test_disabled_provider_explains_required_configuration(self):
        with self.assertRaisesRegex(ASRUnavailableError, "ASR_PROVIDER"):
            await DisabledASRProvider().transcribe(
                Path("unused.wav"),
                language="zh",
            )

    async def test_openai_compatible_provider_parses_timestamp_segments(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers["authorization"], "Bearer test-key")
            self.assertIn("multipart/form-data", request.headers["content-type"])
            return httpx.Response(
                200,
                json={
                    "text": "第一句。第二句。",
                    "segments": [
                        {"start": 0.0, "end": 1.5, "text": "第一句。"},
                        {"start": 1.5, "end": 3.0, "text": "第二句。"},
                    ],
                },
            )

        provider = OpenAICompatibleASRProvider(
            api_url="https://asr.example.test/v1/audio/transcriptions",
            api_key="test-key",
            model="whisper-test",
            transport=httpx.MockTransport(handler),
        )
        audio = self.test_root / f"{uuid4().hex}.wav"
        audio.write_bytes(b"RIFF-test-wave")

        result = await provider.transcribe(audio, language="zh")

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].start_seconds, 0)
        self.assertEqual(result[1].end_seconds, 3)
        self.assertEqual(result[1].text, "第二句。")

    async def test_volcengine_turbo_provider_parses_millisecond_segments(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers["x-api-app-key"], "test-app-id")
            self.assertEqual(
                request.headers["x-api-access-key"],
                "test-access-token",
            )
            self.assertEqual(
                request.headers["x-api-resource-id"],
                "volc.bigasr.auc_turbo",
            )
            self.assertEqual(request.headers["x-api-sequence"], "-1")
            payload = json.loads(request.content)
            self.assertEqual(payload["request"]["model_name"], "bigmodel")
            self.assertTrue(payload["audio"]["data"])
            return httpx.Response(
                200,
                headers={
                    "X-Api-Status-Code": "20000000",
                    "X-Api-Message": "OK",
                    "X-Tt-Logid": "test-log-id",
                },
                json={
                    "result": {
                        "text": "第一句。第二句。",
                        "utterances": [
                            {
                                "start_time": 450,
                                "end_time": 1530,
                                "text": "第一句。",
                            },
                            {
                                "start_time": 1530,
                                "end_time": 2990,
                                "text": "第二句。",
                            },
                        ],
                    }
                },
            )

        provider = VolcengineTurboASRProvider(
            app_id="test-app-id",
            access_token="test-access-token",
            transport=httpx.MockTransport(handler),
        )
        audio = self.test_root / f"{uuid4().hex}.wav"
        audio.write_bytes(b"RIFF-test-wave")

        result = await provider.transcribe(audio, language="zh")

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].start_seconds, 0.45)
        self.assertEqual(result[0].end_seconds, 1.53)
        self.assertEqual(result[1].end_seconds, 2.99)
        self.assertEqual(result[1].text, "第二句。")

    async def test_volcengine_turbo_provider_accepts_new_api_key(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers["x-api-key"], "test-api-key")
            self.assertNotIn("x-api-app-key", request.headers)
            return httpx.Response(
                200,
                headers={"X-Api-Status-Code": "20000000"},
                json={
                    "result": {
                        "utterances": [
                            {
                                "start_time": 0,
                                "end_time": 1000,
                                "text": "识别成功。",
                            }
                        ]
                    }
                },
            )

        provider = VolcengineTurboASRProvider(
            api_key="test-api-key",
            transport=httpx.MockTransport(handler),
        )
        audio = self.test_root / f"{uuid4().hex}.wav"
        audio.write_bytes(b"RIFF-test-wave")

        result = await provider.transcribe(audio, language="zh")

        self.assertEqual(result[0].text, "识别成功。")

    async def test_volcengine_turbo_provider_reports_service_error(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={
                    "X-Api-Status-Code": "45000151",
                    "X-Api-Message": "invalid audio format",
                    "X-Tt-Logid": "failure-log-id",
                },
                json={},
            )

        provider = VolcengineTurboASRProvider(
            api_key="test-api-key",
            transport=httpx.MockTransport(handler),
        )
        audio = self.test_root / f"{uuid4().hex}.wav"
        audio.write_bytes(b"invalid-audio")

        with self.assertRaisesRegex(
            ASRTranscriptionError,
            "45000151.*failure-log-id",
        ):
            await provider.transcribe(audio, language="zh")


if __name__ == "__main__":
    unittest.main()
