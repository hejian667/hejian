"""Offline plant disease diagnosis API."""

import logging
from time import perf_counter

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.services import disease_service, rag_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v2/diagnose", tags=["本地叶片病害识别"])
MAX_IMAGE_BYTES = 5 * 1024 * 1024


@router.get("/health")
def disease_health() -> dict[str, bool]:
    try:
        disease_service.ensure_model_loaded()
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        raise HTTPException(status_code=503, detail="本地病害模型未就绪") from error
    return {"model_loaded": True}


@router.post("")
async def diagnose_leaf(file: UploadFile | None = File(default=None)) -> dict:
    started_at = perf_counter()
    try:
        if file is None:
            raise HTTPException(status_code=400, detail="请上传图片文件")
        if not file.content_type or not file.content_type.lower().startswith("image/"):
            raise HTTPException(status_code=400, detail="文件类型必须为 image/*")
        image_bytes = await file.read(MAX_IMAGE_BYTES + 1)
        if not image_bytes:
            raise HTTPException(status_code=400, detail="上传文件不能为空")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail="图片大小不能超过 5 MB")
        try:
            result = disease_service.diagnose(image_bytes)
        except (ValueError, FileNotFoundError, RuntimeError) as error:
            if isinstance(error, FileNotFoundError):
                raise HTTPException(status_code=503, detail="模型未就绪，请先训练并安装本地病害模型") from error
            raise HTTPException(status_code=400, detail=str(error)) from error
        if result["top3"]:
            try:
                label = disease_service.label_name(result["top3"][0]["label"])
                result["prescription"] = rag_service.answer(
                    f"本地叶片初筛（待复核）：{label}。后续如何管理？",
                    top_k=3,
                )
            except Exception as error:
                logger.warning("病害识别完成，但本地防治知识检索暂不可用 (%s)", type(error).__name__)
                result["prescription"] = None
        else:
            result["prescription"] = None
        return result
    finally:
        if file is not None:
            await file.close()
        logger.info("本地病害诊断请求耗时 %.1f ms", (perf_counter() - started_at) * 1000)
