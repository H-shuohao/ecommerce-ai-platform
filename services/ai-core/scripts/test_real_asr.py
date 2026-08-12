from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from services.asr_service import ASRService, build_asr_provider


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Call the configured real ASR provider for one local media file.",
    )
    parser.add_argument("media_path", type=Path)
    parser.add_argument("--language", default="zh")
    args = parser.parse_args()

    media_path = args.media_path.expanduser().resolve()
    if not media_path.is_file():
        raise SystemExit(f"文件不存在: {media_path}")

    provider = build_asr_provider()
    if media_path.suffix.lower() == ".wav":
        segments = await provider.transcribe(
            media_path,
            language=args.language,
        )
    else:
        service = ASRService(provider=provider)
        segments = await service.transcribe_video(
            media_path,
            language=args.language,
        )

    print(
        json.dumps(
            {
                "provider": provider.__class__.__name__,
                "segment_count": len(segments),
                "segments": [
                    segment.model_dump()
                    for segment in segments
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
