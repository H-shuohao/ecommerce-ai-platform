from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Protocol
from uuid import uuid4

import httpx

from app.schemas.live_clips import TranscriptSegment
from config import settings
from services.ffmpeg_service import FFmpegService, ffmpeg_service
from services.media_storage_service import MediaStorageService, media_storage_service


class ASRUnavailableError(RuntimeError):
    pass


class ASRTranscriptionError(RuntimeError):
    pass


class ASRProvider(Protocol):
    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
    ) -> list[TranscriptSegment]: ...


class OpenAICompatibleASRProvider:
    def __init__(
        self,
        *,
        api_url: str = settings.ASR_API_URL,
        api_key: str = settings.ASR_API_KEY,
        model: str = settings.ASR_MODEL,
        timeout_seconds: float = settings.ASR_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
    ) -> list[TranscriptSegment]:
        if not self.api_url or not self.api_key:
            raise ASRUnavailableError(
                "批量 ASR 尚未配置：请设置 ASR_API_URL 和 ASR_API_KEY"
            )
        headers = {"Authorization": f"Bearer {self.api_key}"}
        data = {
            "model": self.model,
            "language": language,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "segment",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
            ) as client:
                with audio_path.open("rb") as audio:
                    response = await client.post(
                        self.api_url,
                        headers=headers,
                        data=data,
                        files={"file": (audio_path.name, audio, "audio/wav")},
                    )
        except (OSError, httpx.HTTPError) as error:
            raise ASRTranscriptionError(f"调用批量 ASR 失败: {error}") from error
        if response.status_code >= 400:
            detail = response.text.strip()
            raise ASRTranscriptionError(
                f"批量 ASR 返回 HTTP {response.status_code}: "
                f"{detail[:500] or '未知错误'}"
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise ASRTranscriptionError("批量 ASR 没有返回有效 JSON") from error

        raw_segments = payload.get("segments")
        if not isinstance(raw_segments, list):
            raise ASRTranscriptionError(
                "批量 ASR 未返回 segments；请启用 verbose_json 分段时间戳"
            )
        segments: list[TranscriptSegment] = []
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            try:
                segment = TranscriptSegment(
                    start_seconds=float(item["start"]),
                    end_seconds=float(item["end"]),
                    text=text,
                )
            except (KeyError, TypeError, ValueError) as error:
                raise ASRTranscriptionError(
                    "批量 ASR 返回了无效的分段时间戳"
                ) from error
            segments.append(segment)
        if not segments:
            raise ASRTranscriptionError("批量 ASR 没有识别出有效语音")
        return segments


class VolcengineTurboASRProvider:
    """Transcribe local audio with Volcano Engine's BigASR turbo API."""

    SUCCESS_CODE = "20000000"
    MAX_AUDIO_BYTES = 100 * 1024 * 1024

    def __init__(
        self,
        *,
        api_url: str = settings.ASR_VOLC_API_URL,
        api_key: str = settings.ASR_VOLC_API_KEY,
        app_id: str = settings.ASR_VOLC_APP_ID,
        access_token: str = settings.ASR_VOLC_ACCESS_TOKEN,
        resource_id: str = settings.ASR_VOLC_RESOURCE_ID,
        timeout_seconds: float = settings.ASR_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_url = api_url
        self.api_key = api_key
        self.app_id = app_id
        self.access_token = access_token
        self.resource_id = resource_id
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": str(uuid4()),
            "X-Api-Sequence": "-1",
        }
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
            return headers
        if self.app_id and self.access_token:
            headers["X-Api-App-Key"] = self.app_id
            headers["X-Api-Access-Key"] = self.access_token
            return headers
        raise ASRUnavailableError(
            "火山引擎批量 ASR 尚未配置：新版控制台请设置 "
            "ASR_VOLC_API_KEY；旧版控制台请设置 "
            "ASR_VOLC_APP_ID 和 ASR_VOLC_ACCESS_TOKEN"
        )

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
    ) -> list[TranscriptSegment]:
        del language  # The default BigASR model supports Chinese/English mixing.
        try:
            audio_size = audio_path.stat().st_size
            if audio_size <= 0:
                raise ASRTranscriptionError("待识别的音频文件为空")
            if audio_size > self.MAX_AUDIO_BYTES:
                raise ASRTranscriptionError(
                    "音频文件超过火山引擎极速版 100MB 限制；"
                    "请缩短视频或改用 URL/异步录音文件识别"
                )
            audio_data = await asyncio.to_thread(audio_path.read_bytes)
        except OSError as error:
            raise ASRTranscriptionError(f"读取待识别音频失败: {error}") from error

        uid = self.app_id or self.api_key
        payload = {
            "user": {"uid": uid},
            "audio": {
                "data": base64.b64encode(audio_data).decode("ascii"),
            },
            "request": {
                "model_name": "bigmodel",
                "enable_itn": True,
                "enable_punc": True,
                "enable_ddc": True,
            },
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    self.api_url,
                    headers=self._headers(),
                    json=payload,
                )
        except httpx.HTTPError as error:
            raise ASRTranscriptionError(
                f"调用火山引擎批量 ASR 失败: {error}"
            ) from error

        if response.status_code >= 400:
            detail = response.text.strip()
            raise ASRTranscriptionError(
                f"火山引擎批量 ASR 返回 HTTP {response.status_code}: "
                f"{detail[:500] or '未知错误'}"
            )
        status_code = response.headers.get("X-Api-Status-Code", "")
        status_message = response.headers.get("X-Api-Message", "")
        log_id = response.headers.get("X-Tt-Logid", "")
        if status_code != self.SUCCESS_CODE:
            diagnostics = ", ".join(
                item
                for item in (
                    f"状态码={status_code or '缺失'}",
                    f"消息={status_message}" if status_message else "",
                    f"log_id={log_id}" if log_id else "",
                )
                if item
            )
            raise ASRTranscriptionError(
                f"火山引擎批量 ASR 识别失败（{diagnostics}）"
            )

        try:
            body = response.json()
        except ValueError as error:
            raise ASRTranscriptionError(
                "火山引擎批量 ASR 没有返回有效 JSON"
            ) from error
        result = body.get("result")
        raw_utterances = (
            result.get("utterances") if isinstance(result, dict) else None
        )
        if not isinstance(raw_utterances, list):
            raise ASRTranscriptionError(
                "火山引擎批量 ASR 未返回 utterances 分句时间戳"
            )

        segments: list[TranscriptSegment] = []
        for item in raw_utterances:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            try:
                start_seconds = float(item["start_time"]) / 1000
                end_seconds = float(item["end_time"]) / 1000
                segment = TranscriptSegment(
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    text=text,
                )
            except (KeyError, TypeError, ValueError) as error:
                raise ASRTranscriptionError(
                    "火山引擎批量 ASR 返回了无效的分句时间戳"
                ) from error
            segments.append(segment)
        if not segments:
            raise ASRTranscriptionError(
                "火山引擎批量 ASR 没有识别出有效语音"
            )
        return segments


class DisabledASRProvider:
    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
    ) -> list[TranscriptSegment]:
        del audio_path, language
        raise ASRUnavailableError(
            "直播回放没有手工转写，且批量 ASR 未启用；"
            "请配置 ASR_PROVIDER=volcengine-turbo 或 openai-compatible"
        )


def build_asr_provider() -> ASRProvider:
    if settings.ASR_PROVIDER == "volcengine-turbo":
        return VolcengineTurboASRProvider()
    if settings.ASR_PROVIDER == "openai-compatible":
        return OpenAICompatibleASRProvider()
    if settings.ASR_PROVIDER == "disabled":
        return DisabledASRProvider()
    raise ASRUnavailableError(
        f"不支持的 ASR_PROVIDER: {settings.ASR_PROVIDER}"
    )


class ASRService:
    def __init__(
        self,
        *,
        provider: ASRProvider | None = None,
        ffmpeg: FFmpegService = ffmpeg_service,
        storage_service: MediaStorageService = media_storage_service,
    ) -> None:
        self.provider = provider or build_asr_provider()
        self.ffmpeg = ffmpeg
        self.storage_service = storage_service

    async def transcribe_video(
        self,
        source_path: Path,
        *,
        language: str = "zh",
    ) -> list[TranscriptSegment]:
        if not source_path.is_file():
            raise FileNotFoundError("ASR 找不到直播回放源文件")
        audio_path = self.storage_service.reserve_temporary_path(".wav")
        try:
            await asyncio.to_thread(
                self.ffmpeg.extract_audio,
                source_path,
                audio_path,
            )
            return await self.provider.transcribe(
                audio_path,
                language=language,
            )
        finally:
            audio_path.unlink(missing_ok=True)


asr_service = ASRService()
