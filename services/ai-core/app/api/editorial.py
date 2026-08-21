from __future__ import annotations

import csv
import html as html_lib
import io
import json
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from pydantic import ValidationError
from fastapi.responses import StreamingResponse

from app.core.security import analysis_execute_access, business_review_access, service_access
from app.schemas.editorial import (
    AnalyticsImportResult,
    ArticleImage,
    ArticleImageCreate,
    ArticleImageGenerateRequest,
    ArticleImagePlan,
    ArticleImagePlanCreateRequest,
    ArticleImagePlanReviewRequest,
    ArticleReviewRequest,
    CodexRedrawTask,
    EditorialArticle,
    EditorialArticlePreview,
    EditorialArticleUpdate,
    EditorialDeliveryDraft,
    EditorialWorkspace,
    HotspotCandidate,
    HotspotRun,
    HotspotRunResult,
    HotspotRunRequest,
    ImageReviewRequest,
    ImageProviderStatus,
    PerformanceSnapshot,
    PerformanceSnapshotInput,
    PlatformAdaptationRequest,
    PublicationCreate,
    PublicationPackage,
    PublicationRecord,
)
from config import settings
from services.editorial_content_service import (
    editorial_article_service,
    publication_package_service,
)
from services.editorial_analytics_service import editorial_analytics_service
from services.editorial_image_service import editorial_image_service
from services.editorial_pipeline_service import editorial_pipeline_service
from services.editorial_repository import editorial_repository
from services.media_storage_service import AssetFileError, AssetFileTooLargeError
from app.schemas.media_assets import MediaAssetCreate
from services.media_asset_service import media_asset_service
from services.media_storage_service import media_storage_service


router = APIRouter(prefix="/api/v1/editorial", tags=["热点内容工作台"])


@router.post(
    "/runs",
    response_model=HotspotRun,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(analysis_execute_access)],
    summary="人工触发一次热点采集与内容生产",
)
async def create_hotspot_run(
    request: HotspotRunRequest,
    idempotency_key: str | None = Header(
        default=None, alias="X-Idempotency-Key", min_length=1, max_length=160
    ),
) -> HotspotRun:
    return editorial_pipeline_service.submit(
        topic=request.topic,
        slot=request.slot,
        idempotency_key=idempotency_key,
        force=request.force,
    )


@router.get(
    "/runs",
    response_model=list[HotspotRun],
    dependencies=[Depends(service_access)],
)
async def list_hotspot_runs(
    run_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(queued|running|succeeded|no_candidate|failed)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[HotspotRun]:
    return editorial_repository.list_runs(status=run_status, limit=limit)


@router.get(
    "/runs/{run_id}",
    response_model=HotspotRun,
    dependencies=[Depends(service_access)],
)
async def get_hotspot_run(run_id: str) -> HotspotRun:
    run = editorial_repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="热点运行不存在")
    return run


@router.get(
    "/runs/{run_id}/result",
    response_model=HotspotRunResult,
    dependencies=[Depends(service_access)],
)
async def get_hotspot_run_result(run_id: str) -> HotspotRunResult:
    run = editorial_repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="热点运行不存在")
    return HotspotRunResult(
        run=run,
        candidates=editorial_repository.list_candidates(run_id=run_id, limit=100),
    )


@router.get(
    "/candidates",
    response_model=list[HotspotCandidate],
    dependencies=[Depends(service_access)],
)
async def list_hotspot_candidates(
    run_id: str | None = None,
    candidate_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(candidate|selected|blocked|rejected)$",
    ),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[HotspotCandidate]:
    return editorial_repository.list_candidates(
        run_id=run_id, status=candidate_status, limit=limit
    )


@router.get(
    "/articles",
    response_model=list[EditorialArticle],
    dependencies=[Depends(service_access)],
)
async def list_editorial_articles(
    article_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[EditorialArticle]:
    return editorial_repository.list_articles(status=article_status, limit=limit)


@router.post(
    "/candidates/{candidate_id}/article",
    response_model=EditorialArticle,
    dependencies=[Depends(business_review_access)],
    summary="为合格候选生成事实稿，或为强热度线索生成热点观察稿",
)
async def generate_candidate_article(candidate_id: str) -> EditorialArticle:
    try:
        return await editorial_article_service.generate_candidate(candidate_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.get(
    "/articles/{article_id}",
    response_model=EditorialArticle,
    dependencies=[Depends(service_access)],
)
async def get_editorial_article(article_id: str) -> EditorialArticle:
    article = editorial_repository.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return article


@router.get(
    "/articles/{article_id}/preview",
    response_model=EditorialArticlePreview,
    dependencies=[Depends(service_access)],
    summary="获取可直接复制到内容平台的排版预览",
)
async def get_editorial_article_preview(article_id: str) -> EditorialArticlePreview:
    try:
        return publication_package_service.preview(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error


@router.get(
    "/articles/{article_id}/delivery",
    response_model=EditorialDeliveryDraft,
    dependencies=[Depends(service_access)],
    summary="获取供人工复制粘贴的今日头条完整成稿",
)
async def get_editorial_delivery(article_id: str) -> EditorialDeliveryDraft:
    try:
        return publication_package_service.delivery(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/articles/{article_id}/delivery.zip",
    dependencies=[Depends(service_access)],
    summary="下载包含文章、来源和全部配图的成稿压缩包",
)
async def download_editorial_delivery(article_id: str) -> StreamingResponse:
    try:
        delivery = publication_package_service.delivery(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not delivery.ready:
        raise HTTPException(
            status_code=409,
            detail="成稿尚未就绪：" + "；".join(delivery.blockers),
        )

    article = editorial_repository.get_article(article_id)
    assert article is not None
    archive = io.BytesIO()
    manifest_images: list[dict[str, object]] = []
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        article_html = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f"<title>{html_lib.escape(delivery.title)}</title></head><body>"
            f"<h1>{html_lib.escape(delivery.title)}</h1>"
            f"<p>{html_lib.escape(delivery.summary)}</p>"
            f"{delivery.body_html}<p>{' '.join('#' + tag for tag in delivery.tags)}</p>"
            "</body></html>"
        )
        bundle.writestr("article.txt", delivery.copy_text.encode("utf-8"))
        bundle.writestr("article.html", article_html.encode("utf-8"))
        source_lines = [
            f"{item.source_name or item.platform}｜{item.title}\n{item.url}"
            for item in article.citations
        ]
        bundle.writestr("sources.txt", "\n\n".join(source_lines).encode("utf-8"))

        for index, image in enumerate(delivery.images, start=1):
            asset = media_asset_service.get(image.asset_id)
            if asset is None:
                raise HTTPException(status_code=409, detail=f"{image.label}素材不存在")
            suffix = Path(asset.original_filename or "").suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
                suffix = {
                    "image/jpeg": ".jpg",
                    "image/png": ".png",
                    "image/webp": ".webp",
                }.get(asset.content_type or "", ".img")
            filename = f"{index:02d}-{image.role}-{image.position}{suffix}"
            if asset.storage_provider == "local":
                try:
                    path = media_storage_service.resolve(asset.uri)
                except AssetFileError as error:
                    raise HTTPException(status_code=409, detail=str(error)) from error
                if not path.is_file():
                    raise HTTPException(status_code=409, detail=f"{image.label}文件不存在")
                bundle.write(path, filename)
            else:
                filename = f"{index:02d}-{image.role}-{image.position}.url.txt"
                bundle.writestr(filename, asset.uri.encode("utf-8"))
            manifest_images.append(
                {
                    "label": image.label,
                    "filename": filename,
                    "attribution": image.attribution,
                    "sha256": image.sha256,
                }
            )

        bundle.writestr(
            "manifest.json",
            json.dumps(
                {
                    "platform": "toutiao",
                    "publishing_mode": "manual",
                    "title": delivery.title,
                    "images": manifest_images,
                    "instructions": [
                        "人工复制 article.html 或 article.txt 中的正文",
                        "按正文中的配图标记依次上传图片",
                        "人工检查预览并完成最终发布",
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8"),
        )
    archive.seek(0)
    return StreamingResponse(
        archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="toutiao-draft-{article_id[:8]}.zip"'
        },
    )


@router.patch(
    "/articles/{article_id}",
    response_model=EditorialArticle,
    dependencies=[Depends(business_review_access)],
)
async def update_editorial_article(
    article_id: str, request: EditorialArticleUpdate
) -> EditorialArticle:
    try:
        return editorial_article_service.update(article_id, request)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/review",
    response_model=EditorialArticle,
    dependencies=[Depends(business_review_access)],
)
async def review_editorial_article(
    article_id: str, request: ArticleReviewRequest
) -> EditorialArticle:
    try:
        return editorial_article_service.review(
            article_id, action=request.action, comment=request.comment
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/adaptations",
    response_model=EditorialArticle,
    dependencies=[Depends(business_review_access)],
    summary="生成微信公众号或百家号平台化候选稿",
)
async def create_platform_adaptation(
    article_id: str, request: PlatformAdaptationRequest
) -> EditorialArticle:
    try:
        return await editorial_article_service.adapt(article_id, request.platform)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.get(
    "/articles/{article_id}/images",
    response_model=list[ArticleImage],
    dependencies=[Depends(service_access)],
)
async def list_article_images(article_id: str) -> list[ArticleImage]:
    if editorial_repository.get_article(article_id) is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return editorial_repository.list_images(article_id)


@router.get(
    "/articles/{article_id}/images/plan",
    response_model=ArticleImagePlan | None,
    dependencies=[Depends(service_access)],
    summary="读取当前文章版本的内容驱动配图方案",
)
async def get_article_image_plan(article_id: str) -> ArticleImagePlan | None:
    try:
        return editorial_image_service.get_plan(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error


@router.post(
    "/articles/{article_id}/images/plan",
    response_model=ArticleImagePlan,
    dependencies=[Depends(business_review_access)],
    summary="先总结全文，再由大模型规划必要的正文配图",
)
async def create_article_image_plan(
    article_id: str, request: ArticleImagePlanCreateRequest
) -> ArticleImagePlan:
    try:
        return await editorial_image_service.create_plan(article_id, force=request.force)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/images/plan/review",
    response_model=ArticleImagePlan,
    dependencies=[Depends(business_review_access)],
    summary="人工批准配图方案后才允许调用图片生成接口",
)
async def review_article_image_plan(
    article_id: str, request: ArticleImagePlanReviewRequest
) -> ArticleImagePlan:
    try:
        return editorial_image_service.approve_plan(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/images/provider-status",
    response_model=ImageProviderStatus,
    dependencies=[Depends(service_access)],
    summary="检查图片生成器配置状态（不返回密钥）",
)
async def get_image_provider_status() -> ImageProviderStatus:
    return ImageProviderStatus.model_validate(editorial_image_service.provider_status())


@router.post(
    "/articles/{article_id}/images/generate",
    response_model=list[ArticleImage],
    dependencies=[Depends(business_review_access)],
)
async def generate_article_images(article_id: str) -> list[ArticleImage]:
    try:
        return await editorial_image_service.generate_default_set(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/images/generate-one",
    response_model=ArticleImage,
    dependencies=[Depends(business_review_access)],
    summary="只生成一个指定图位",
)
async def generate_one_article_image(
    article_id: str, request: ArticleImageGenerateRequest
) -> ArticleImage:
    try:
        return await editorial_image_service.generate_one(
            article_id, role=request.role, position=request.position
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/images",
    response_model=ArticleImage,
    dependencies=[Depends(business_review_access)],
)
async def attach_article_image(
    article_id: str,
    role: Annotated[str, Form(pattern="^(cover|body)$")],
    position: Annotated[int, Form(ge=0, le=3)],
    generation_method: Annotated[
        str,
        Form(pattern="^(volc_generated|official|screenshot|codex_generated|manual)$"),
    ] = "manual",
    asset_id: Annotated[str | None, Form()] = None,
    source_url: Annotated[str | None, Form(max_length=2000)] = None,
    attribution: Annotated[str | None, Form(max_length=1000)] = None,
    prompt: Annotated[str | None, Form(max_length=4000)] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> ArticleImage:
    try:
        request = ArticleImageCreate(
            role=role,
            position=position,
            generation_method=generation_method,
            asset_id=asset_id,
            source_url=source_url,
            attribution=attribution,
            prompt=prompt,
        )
        return await editorial_image_service.attach_upload(
            article_id=article_id, request=request, upload=file
        )
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors()) from error
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except AssetFileTooLargeError as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except (AssetFileError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post(
    "/images/{image_id}/review",
    response_model=ArticleImage,
    dependencies=[Depends(business_review_access)],
)
async def review_article_image(
    image_id: str, request: ImageReviewRequest
) -> ArticleImage:
    try:
        return editorial_image_service.review(
            image_id, action=request.action, reason=request.reason
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error


@router.get(
    "/images/{image_id}/codex-redraw-task",
    response_model=CodexRedrawTask,
    dependencies=[Depends(service_access)],
)
async def get_codex_redraw_task(image_id: str) -> CodexRedrawTask:
    try:
        return editorial_image_service.codex_redraw_task(image_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/articles/{article_id}/publication-package",
    response_model=PublicationPackage,
    dependencies=[Depends(service_access)],
)
async def get_publication_package(article_id: str) -> PublicationPackage:
    try:
        return publication_package_service.get_or_create(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/publication-preview",
    response_model=PublicationPackage,
    dependencies=[Depends(business_review_access)],
)
async def upload_publication_preview(
    article_id: str,
    file: Annotated[UploadFile, File(description="Chrome 填表后的预览截图")],
) -> PublicationPackage:
    package = editorial_repository.get_package_by_article(article_id)
    if package is None:
        raise HTTPException(status_code=409, detail="请先生成发布包")
    try:
        stored = await media_storage_service.store(file)
        if stored.asset_type != "image":
            raise AssetFileError("预览留档必须是图片")
        asset = media_asset_service.create(
            MediaAssetCreate(
                asset_type="image",
                title=f"今日头条发布预览 {article_id[:8]}",
                uri=stored.uri,
                source="toutiao-chrome-preview",
                tags=["editorial", "toutiao", "publication-preview"],
                storage_provider="local",
                original_filename=stored.original_filename,
                content_type=stored.content_type,
                size_bytes=stored.size_bytes,
                sha256=stored.sha256,
            )
        )
        updated = editorial_repository.attach_package_preview(article_id, asset.id)
        if updated is None:
            raise ValueError("发布包当前状态不能替换预览截图")
        return updated
    except AssetFileTooLargeError as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except (AssetFileError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post(
    "/articles/{article_id}/filled",
    response_model=PublicationPackage,
    dependencies=[Depends(business_review_access)],
)
async def mark_article_filled(article_id: str) -> PublicationPackage:
    try:
        return publication_package_service.mark_filled(article_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/publications",
    response_model=PublicationRecord,
    dependencies=[Depends(business_review_access)],
)
async def create_publication(request: PublicationCreate) -> PublicationRecord:
    article = editorial_repository.get_article(request.article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    if article.status != "filled":
        raise HTTPException(status_code=409, detail="必须先完成 Chrome 填充与人工发布确认")
    try:
        return editorial_repository.create_publication(
            article_id=request.article_id,
            article_url=str(request.article_url),
            operator=request.operator,
            notes=request.notes,
            published_at=request.published_at,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _store_snapshot(request: PerformanceSnapshotInput) -> tuple[PerformanceSnapshot, bool]:
    if editorial_repository.get_publication(request.publication_id) is None:
        raise KeyError("发布记录不存在")
    return editorial_repository.upsert_snapshot(**request.model_dump())


@router.post(
    "/analytics",
    response_model=PerformanceSnapshot,
    dependencies=[Depends(business_review_access)],
)
async def record_performance_snapshot(
    request: PerformanceSnapshotInput,
) -> PerformanceSnapshot:
    try:
        snapshot, _ = _store_snapshot(request)
        return snapshot
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error


@router.post(
    "/analytics/import",
    response_model=AnalyticsImportResult,
    dependencies=[Depends(business_review_access)],
)
async def import_performance_csv(
    file: Annotated[UploadFile, File(description="UTF-8 CSV 效果数据")],
) -> AnalyticsImportResult:
    payload = await file.read(settings.EDITORIAL_MAX_CSV_MB * 1024 * 1024 + 1)
    await file.close()
    if len(payload) > settings.EDITORIAL_MAX_CSV_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV 超过大小限制")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=400, detail="CSV 必须使用 UTF-8 编码") from error
    reader = csv.DictReader(io.StringIO(text))
    required = {
        "publication_id",
        "checkpoint_hours",
        "impressions",
        "reads",
        "likes",
        "comments",
        "favorites",
        "shares",
    }
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        missing = sorted(required - set(reader.fieldnames or []))
        raise HTTPException(status_code=400, detail=f"CSV 缺少字段: {', '.join(missing)}")
    imported = updated = 0
    errors: list[str] = []
    snapshots: list[PerformanceSnapshot] = []
    for line_number, row in enumerate(reader, start=2):
        try:
            request = PerformanceSnapshotInput.model_validate(
                {
                    "publication_id": row.get("publication_id"),
                    "checkpoint_hours": row.get("checkpoint_hours"),
                    "impressions": row.get("impressions"),
                    "reads": row.get("reads"),
                    "likes": row.get("likes"),
                    "comments": row.get("comments"),
                    "favorites": row.get("favorites"),
                    "shares": row.get("shares"),
                    "completion_rate": row.get("completion_rate") or None,
                    "recorded_at": row.get("recorded_at") or None,
                }
            )
            snapshot, existed = _store_snapshot(request)
            snapshots.append(snapshot)
            if existed:
                updated += 1
            else:
                imported += 1
        except (ValidationError, KeyError, ValueError) as error:
            errors.append(f"第 {line_number} 行: {str(error)[:300]}")
    return AnalyticsImportResult(
        imported=imported, updated=updated, errors=errors, snapshots=snapshots
    )


@router.get(
    "/workspace",
    response_model=EditorialWorkspace,
    dependencies=[Depends(service_access)],
)
async def get_editorial_workspace() -> EditorialWorkspace:
    publications = editorial_repository.list_publications(limit=100)
    review = editorial_analytics_service.build_review()
    return EditorialWorkspace(
        runs=editorial_repository.list_runs(limit=50),
        candidates=editorial_repository.list_candidates(limit=100),
        articles=editorial_repository.list_articles(limit=100),
        publications=publications,
        due_snapshots=editorial_repository.due_snapshots(),
        sample_size=int(review["sample_size"]),
        insight_mode=review["mode"],
        performance_review=review,
    )
