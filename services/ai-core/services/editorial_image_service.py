from __future__ import annotations

import asyncio
import base64
import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import UploadFile

from app.schemas.editorial import (
    ArticleImage,
    ArticleImageCreate,
    ArticleImagePlan,
    ArticleImagePlanItem,
    CodexRedrawTask,
)
from app.schemas.media_assets import MediaAssetCreate
from config import settings
from services.editorial_repository import EditorialRepository, editorial_repository
from services.media_asset_service import MediaAssetService, media_asset_service
from services.media_storage_service import MediaStorageService, media_storage_service
from services.llm_service import LLMService, llm_service


class ImageGenerationError(RuntimeError):
    pass


class VolcanoImageProvider:
    def __init__(self) -> None:
        self.endpoint = settings.IMAGE_API_ENDPOINT
        self.api_key = settings.IMAGE_API_KEY
        self.model_id = settings.IMAGE_MODEL_ID
        self.timeout = settings.IMAGE_API_TIMEOUT_SECONDS

    @property
    def configured(self) -> bool:
        return bool(self.endpoint and self.api_key and self.model_id)

    @staticmethod
    def _extract_payload(payload: dict[str, object]) -> tuple[str | None, str | None]:
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            item = data[0]
        elif isinstance(data, dict):
            item = data
        else:
            item = payload
        url = item.get("url") if isinstance(item.get("url"), str) else None
        encoded = item.get("b64_json") if isinstance(item.get("b64_json"), str) else None
        return url, encoded

    def request_body(self, prompt: str) -> dict[str, object]:
        # Ratio tokens such as "16:9" are frequently interpreted by image
        # models as literal overlay text. Keep layout intent, never the token.
        safe_prompt = re.sub(
            r"(?<!\d)16\s*[:：]\s*9(?!\d)", "宽幅横版构图", prompt
        )
        safe_prompt += (
            "；画幅和尺寸要求仅用于控制画布，不得把比例数字或尺寸说明画进画面；"
            "不得出现水印、平台徽标或无意义乱码。"
        )
        return {
            "model": self.model_id,
            "prompt": safe_prompt,
            "size": "2K",
            "sequential_image_generation": "disabled",
            "stream": False,
            "response_format": "url",
            "watermark": False,
        }

    @staticmethod
    def _provider_error(response: httpx.Response) -> str:
        request_id = response.headers.get("x-request-id") or response.headers.get("x-tt-logid")
        message = ""
        code = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                message = str(error.get("message") or "").strip()
                code = str(error.get("code") or error.get("type") or "").strip()
            else:
                message = str(payload.get("message") or "").strip()
                code = str(payload.get("code") or "").strip()
        detail = " / ".join(part for part in (code, message) if part)
        suffix = f"；请求 ID {request_id}" if request_id else ""
        return f"火山图像 API 返回 {response.status_code}{f'：{detail}' if detail else ''}{suffix}"

    async def generate(self, *, prompt: str) -> tuple[bytes, str]:
        if not self.configured:
            raise ImageGenerationError("火山图像 API 尚未配置")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        request_body = self.request_body(prompt)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
                response = await client.post(self.endpoint, headers=headers, json=request_body)
                if response.is_error:
                    raise ImageGenerationError(self._provider_error(response))
                try:
                    payload = response.json()
                except ValueError as error:
                    raise ImageGenerationError("火山图像 API 返回了无法解析的响应") from error
                if not isinstance(payload, dict):
                    raise ImageGenerationError("图像 API 返回格式错误")
                url, encoded = self._extract_payload(payload)
                if encoded:
                    try:
                        return base64.b64decode(encoded, validate=True), "image/png"
                    except ValueError as error:
                        raise ImageGenerationError("图像 API 返回的 Base64 无效") from error
                if not url:
                    raise ImageGenerationError("图像 API 未返回图片")
                image_response = await client.get(url)
                if image_response.is_error:
                    raise ImageGenerationError(
                        f"下载生成图片失败（HTTP {image_response.status_code}）"
                    )
                content_type = image_response.headers.get("content-type", "image/png").split(";", 1)[0]
                if content_type not in {"image/png", "image/jpeg", "image/webp"}:
                    raise ImageGenerationError("图像 API 返回了不支持的文件类型")
                if len(image_response.content) > settings.ASSET_MAX_UPLOAD_MB * 1024 * 1024:
                    raise ImageGenerationError("生成图片超过素材大小限制")
                return image_response.content, content_type
        except ImageGenerationError:
            raise
        except httpx.TimeoutException as error:
            raise ImageGenerationError("火山图像 API 请求超时，请稍后重试") from error
        except httpx.RequestError as error:
            raise ImageGenerationError(f"无法连接火山图像 API：{type(error).__name__}") from error


class EditorialImageService:
    def __init__(
        self,
        *,
        repository: EditorialRepository = editorial_repository,
        storage: MediaStorageService = media_storage_service,
        assets: MediaAssetService = media_asset_service,
        provider: VolcanoImageProvider | None = None,
        model: LLMService = llm_service,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.assets = assets
        self.provider = provider or VolcanoImageProvider()
        self.model = model

    @staticmethod
    def _extract_json(text: str) -> dict[str, object]:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("配图模型没有返回有效 JSON")
        value = json.loads(text[start : end + 1])
        if not isinstance(value, dict):
            raise ValueError("配图方案必须是 JSON 对象")
        return value

    @staticmethod
    def _sections(body: str) -> list[tuple[str, str]]:
        matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", body))
        sections: list[tuple[str, str]] = []
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
            sections.append((match.group(1).strip(), body[match.end() : end].strip()))
        return sections

    @staticmethod
    def _visual_constraints() -> str:
        return (
            "宽幅横版科技媒体视觉，画幅比例仅用于控制画布，不得把比例数字或尺寸说明画进画面。"
            "不得出现水印、平台徽标、明显 AI 标识或无意义乱码；不要虚构数据、产品界面、榜单或官方截图。"
            "允许与主题直接相关的物体、场景、人物背影、抽象图形和少量准确中文；不要自行添加标题和口号。"
            "画面自然、可信、有编辑审美，避免廉价霓虹、元素堆砌和模板化科技背景。"
        )

    @classmethod
    def _cover_item(cls, article, content_summary: str) -> ArticleImagePlanItem:
        return ArticleImagePlanItem(
            role="cover",
            position=0,
            label="封面图",
            section_heading=None,
            article_excerpt=content_summary,
            rationale="封面必须概括全文核心事件、主要矛盾和读者关系。",
            prompt=(
                f"{cls._visual_constraints()} 根据以下文章总结设计封面主视觉：{content_summary}。"
                "用一个清晰的视觉焦点表达核心事件和矛盾，保留适量留白；画面文字不是必需，"
                "如确有必要只能使用与文章事实一致的极短中文关键词。"
            ),
            recommended_method="ai_generated",
            confidence=1.0,
        )

    @classmethod
    def _fallback_plan(cls, article, reason: str) -> tuple[str, list[ArticleImagePlanItem], str]:
        content_summary = re.sub(r"\s+", " ", article.summary).strip()[:220]
        items = [cls._cover_item(article, content_summary)]
        sections = cls._sections(article.body)
        useful = [
            (heading, text)
            for heading, text in sections
            if any(word in heading + text[:220] for word in ("步骤", "清单", "影响", "对比", "流程", "如何", "证据"))
        ]
        for position, (heading, text) in enumerate(useful[:2], start=1):
            excerpt = re.sub(r"\s+|\[E\d{4}\]", " ", text).strip()[:180]
            items.append(
                ArticleImagePlanItem(
                    role="body",
                    position=position,
                    label=f"正文配图 {position}",
                    section_heading=heading,
                    article_excerpt=excerpt,
                    rationale=f"“{heading}”包含流程、影响或实操信息，图片能帮助读者快速理解。",
                    prompt=(
                        f"{cls._visual_constraints()} 为文章小节“{heading}”制作解释性插图。"
                        f"文章语义：{excerpt}。画面应增加理解，不要简单复述段落文字。"
                    ),
                    recommended_method="ai_generated",
                    confidence=0.55,
                )
            )
        return content_summary, items, f"模型配图分析未能可靠完成，已生成保守方案，请人工确认：{reason}"

    async def create_plan(self, article_id: str, *, force: bool = False) -> ArticleImagePlan:
        article = self.repository.get_article(article_id)
        if article is None:
            raise KeyError("文章不存在")
        existing = self.repository.get_image_plan(article_id)
        if existing and existing.article_version == article.version and not force:
            return existing

        sections = self._sections(article.body)
        section_text = "\n\n".join(f"## {heading}\n{text}" for heading, text in sections)
        system = (
            "你是中文科技媒体的视觉编辑。先总结文章，再判断正文哪些位置真正需要图片。"
            "封面固定一张；正文图允许 0 到 3 张，不要为了凑数量而配图。"
            "图片必须增加理解，例如解释流程、对比、影响、关键场景或行动步骤；纯铺氛围不算必要。"
            "涉及产品界面、真实数据、榜单或事实截图时推荐 official_material，不得让绘图模型伪造。"
            "只返回 JSON，不要 Markdown。"
        )
        user = f"""请分析下面这篇文章并输出：
{{
  "content_summary": "120至220字，包含核心事件、主要矛盾、读者关系和文章结论",
  "body_images": [
    {{
      "section_heading": "必须逐字匹配正文小节标题",
      "article_excerpt": "该小节中最适合视觉化的原文片段",
      "rationale": "为什么图片能增加理解",
      "recommended_method": "ai_generated 或 official_material",
      "visual_prompt": "给生图模型的中文提示词；描述主体、场景、构图、光线、色彩和风格，不写画幅比例，不杜撰数据",
      "confidence": 0.0
    }}
  ],
  "uncertainty": "没有则为空字符串"
}}

文章标题：{article.selected_title}
现有摘要：{article.summary}
正文：
{section_text or article.body}
"""
        try:
            if not self.model.client:
                raise RuntimeError("大模型客户端未配置")
            raw = await asyncio.to_thread(
                self.model.complete,
                [{"role": "system", "content": system}, {"role": "user", "content": user}],
                max_tokens=1800,
                temperature=0.1,
            )
            payload = self._extract_json(raw)
            content_summary = re.sub(r"\s+", " ", str(payload.get("content_summary") or "")).strip()[:500]
            if len(content_summary) < 40:
                raise ValueError("文章总结过短")
            headings = {heading for heading, _text in sections}
            raw_items = payload.get("body_images")
            if not isinstance(raw_items, list):
                raise ValueError("正文配图列表格式错误")
            items = [self._cover_item(article, content_summary)]
            low_confidence: list[str] = []
            for raw_item in raw_items[:3]:
                if not isinstance(raw_item, dict):
                    continue
                heading = str(raw_item.get("section_heading") or "").strip()
                if heading not in headings:
                    low_confidence.append(f"模型返回了无法定位的小节“{heading or '未填写'}”")
                    continue
                confidence = max(0.0, min(1.0, float(raw_item.get("confidence") or 0)))
                method = str(raw_item.get("recommended_method") or "ai_generated")
                if method not in {"ai_generated", "official_material"}:
                    method = "ai_generated"
                visual_prompt = re.sub(r"(?<!\d)16\s*[:：]\s*9(?!\d)", "宽幅横版", str(raw_item.get("visual_prompt") or "").strip())
                if len(visual_prompt) < 20:
                    low_confidence.append(f"“{heading}”的生图提示词过短")
                    continue
                position = len(items)
                items.append(
                    ArticleImagePlanItem(
                        role="body",
                        position=position,
                        label=f"正文配图 {position}",
                        section_heading=heading,
                        article_excerpt=str(raw_item.get("article_excerpt") or "").strip()[:500],
                        rationale=str(raw_item.get("rationale") or "该图片帮助解释本节内容").strip()[:500],
                        prompt=f"{self._visual_constraints()} {visual_prompt}",
                        recommended_method=method,
                        confidence=confidence,
                    )
                )
                if confidence < 0.72:
                    low_confidence.append(f"“{heading}”配图置信度仅 {confidence:.0%}")
            uncertainty = str(payload.get("uncertainty") or "").strip()
            if uncertainty:
                low_confidence.append(uncertainty[:500])
            review_reason = "；".join(low_confidence) or None
        except Exception as error:
            content_summary, items, review_reason = self._fallback_plan(article, str(error))

        return self.repository.save_image_plan(
            article_id=article.id,
            article_version=article.version,
            content_summary=content_summary,
            items=items,
            needs_review=bool(review_reason),
            review_reason=review_reason,
            model_id=settings.ARK_ENDPOINT_ID,
        )

    def approve_plan(self, article_id: str) -> ArticleImagePlan:
        article = self.repository.get_article(article_id)
        plan = self.repository.get_image_plan(article_id)
        if article is None or plan is None:
            raise KeyError("配图方案不存在")
        if plan.article_version != article.version:
            raise ValueError("文章已经修改，请重新分析配图方案")
        approved = self.repository.approve_image_plan(article_id)
        assert approved is not None
        return approved

    def get_plan(self, article_id: str) -> ArticleImagePlan | None:
        article = self.repository.get_article(article_id)
        plan = self.repository.get_image_plan(article_id)
        if article is None:
            raise KeyError("文章不存在")
        if plan and plan.article_version != article.version:
            return None
        return plan

    def _approved_plan_item(self, article_id: str, role: str, position: int) -> ArticleImagePlanItem:
        plan = self.get_plan(article_id)
        if not plan or plan.status != "approved":
            raise ValueError("请先分析并批准配图方案")
        item = next((item for item in plan.items if item.role == role and item.position == position), None)
        if item is None:
            raise ValueError("该图位不在已批准的配图方案中")
        if item.recommended_method != "ai_generated":
            raise ValueError("该图位建议使用官方素材或截图，请人工上传，不要用 AI 伪造")
        return item

    def _store_bytes(self, *, article_id: str, role: str, position: int, data: bytes, content_type: str):
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[content_type]
        temporary = self.storage.reserve_temporary_path(suffix)
        temporary.write_bytes(data)
        stored = self.storage.store_generated_file(
            temporary,
            content_type=content_type,
            original_filename=f"editorial-{article_id}-{role}-{position}{suffix}",
        )
        return self.assets.create(
            MediaAssetCreate(
                asset_type="image",
                title=f"热点文章 {role} 图 {position}",
                uri=stored.uri,
                source="volcano-image-api",
                tags=["editorial", "ai-hotspot", role],
                storage_provider="local",
                original_filename=stored.original_filename,
                content_type=stored.content_type,
                size_bytes=stored.size_bytes,
                sha256=stored.sha256,
            )
        )

    def provider_status(self) -> dict[str, object]:
        host = urlsplit(self.provider.endpoint).hostname if self.provider.endpoint else None
        model = self.provider.model_id
        model_label = None
        if model:
            model_label = model if len(model) <= 16 else f"{model[:8]}…{model[-4:]}"
        return {
            "provider": "volcano-ark",
            "configured": self.provider.configured,
            "endpoint_host": host,
            "model_label": model_label,
            "image_size": "2K",
        }

    async def generate_one(self, article_id: str, *, role: str, position: int) -> ArticleImage:
        article = self.repository.get_article(article_id)
        if article is None:
            raise KeyError("文章不存在")
        if article.status == "published":
            raise ValueError("已发布文章不能替换图片")
        if not self.provider.configured:
            raise ImageGenerationError("火山图像 API 尚未完整配置，请检查 .env 中的三项图片配置")
        plan_item = self._approved_plan_item(article_id, role, position)
        prompt = plan_item.prompt
        data, content_type = await self.provider.generate(prompt=prompt)
        asset = self._store_bytes(
            article_id=article_id,
            role=role,
            position=position,
            data=data,
            content_type=content_type,
        )
        return self.repository.upsert_image(
            article_id=article_id,
            role=role,
            position=position,
            asset_id=asset.id,
            generation_method="volc_generated",
            source_url=self.provider.endpoint,
            attribution=f"火山图像 API AI 生成；模型 {self.provider.model_id}",
            prompt=prompt,
            sha256=asset.sha256,
        )

    async def generate_default_set(self, article_id: str) -> list[ArticleImage]:
        article = self.repository.get_article(article_id)
        if article is None:
            raise KeyError("文章不存在")
        if not self.provider.configured:
            raise ImageGenerationError("火山图像 API 尚未完整配置，请检查 .env 中的三项图片配置")
        plan = self.get_plan(article_id)
        if not plan or plan.status != "approved":
            raise ValueError("请先分析并批准配图方案")
        existing = {(item.role, item.position): item for item in self.repository.list_images(article_id)}
        for plan_item in plan.items:
            if plan_item.recommended_method != "ai_generated":
                continue
            current = existing.get((plan_item.role, plan_item.position))
            if current and current.asset_id and current.sha256:
                continue
            await self.generate_one(article_id, role=plan_item.role, position=plan_item.position)
        return self.repository.list_images(article_id)

    async def attach_upload(
        self,
        *,
        article_id: str,
        request: ArticleImageCreate,
        upload: UploadFile | None,
    ) -> ArticleImage:
        article = self.repository.get_article(article_id)
        if article is None:
            raise KeyError("文章不存在")
        if article.status == "published":
            raise ValueError("已发布文章不能替换图片")
        asset_id = request.asset_id
        if upload:
            stored = await self.storage.store(upload)
            if stored.asset_type != "image":
                raise ValueError("文章配图只能上传图片")
            asset = self.assets.create(
                MediaAssetCreate(
                    asset_type="image",
                    title=f"热点文章配图 {request.role}-{request.position}",
                    uri=stored.uri,
                    source=request.generation_method,
                    tags=["editorial", request.role],
                    storage_provider="local",
                    original_filename=stored.original_filename,
                    content_type=stored.content_type,
                    size_bytes=stored.size_bytes,
                    sha256=stored.sha256,
                )
            )
            asset_id = asset.id
        if not asset_id:
            raise ValueError("必须上传图片或提供素材 ID")
        asset = self.assets.get(asset_id)
        if asset is None or asset.asset_type != "image":
            raise KeyError("图片素材不存在")
        return self.repository.upsert_image(
            article_id=article_id,
            role=request.role,
            position=request.position,
            asset_id=asset.id,
            generation_method=request.generation_method,
            source_url=request.source_url,
            attribution=request.attribution,
            prompt=request.prompt,
            sha256=asset.sha256,
        )

    def review(self, image_id: str, *, action: str, reason: str | None) -> ArticleImage:
        image = self.repository.review_image(image_id, action=action, reason=reason)
        if image is None:
            raise KeyError("文章图片不存在")
        return image

    def codex_redraw_task(self, image_id: str) -> CodexRedrawTask:
        image = self.repository.get_image(image_id)
        if image is None:
            raise KeyError("文章图片不存在")
        if image.review_status != "rejected" or not image.rejection_reason:
            raise ValueError("只有被驳回的图片才能生成 Codex 重绘任务包")
        article = self.repository.get_article(image.article_id)
        if article is None:
            raise KeyError("文章不存在")
        return CodexRedrawTask(
            article_id=article.id,
            image_id=image.id,
            article_summary=article.summary,
            image_role=image.role,
            position=image.position,
            original_prompt=image.prompt,
            rejection_reason=image.rejection_reason,
            constraints=[
                "宽幅横版构图，画幅要求不得作为文字出现在画面中",
                "画面中不得出现任何文字、字母、数字、角标或比例标记",
                "不得包含不合规水印",
                "不得伪造数据截图",
                "不得使用未经授权的人物肖像",
                "生成后上传素材中心并重新审核",
            ],
        )


editorial_image_service = EditorialImageService()
