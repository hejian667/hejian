"""业务 API 共用的依赖和 JSON 响应。"""

import logging
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import HTTPConnection

from .config import Settings
from .database import User
from .schemas import ApiResponse, FieldError, ValidationDetails
from .sessions import current_session

log = logging.getLogger(__name__)

ERROR_RESPONSES = {
    422: {"model": ApiResponse[ValidationDetails | None], "description": "参数校验失败"},
    500: {"model": ApiResponse[None], "description": "服务器内部错误"},
}


def get_db(request: Request):
    with request.app.state.db() as db:
        yield db


DB = Annotated[Session, Depends(get_db)]


def get_current_user(connection: HTTPConnection, db: DB) -> User:
    session = current_session(db, connection)
    user = db.get(User, session.user_id) if session else None
    if user is None or not user.is_active:
        raise HTTPException(401, "请先登录")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_device(settings: Settings, device: str | None) -> str:
    if device is None:
        return settings.device_ids[0]
    if device not in settings.device_ids:
        raise HTTPException(404, "找不到该设备")
    return device


def install_error_handlers(app: FastAPI):
    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, error: StarletteHTTPException):
        body = ApiResponse(code=error.status_code, message=str(error.detail), data=None)
        return JSONResponse(body.model_dump(mode="json"), status_code=error.status_code, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        # 只返回字段位置和校验信息，避免回显密码等请求原值。
        details = ValidationDetails(errors=[
            FieldError(loc=list(item["loc"]), message=item["msg"]) for item in error.errors()
        ])
        body = ApiResponse(code=422, message="请检查输入的数据范围和格式", data=details)
        return JSONResponse(body.model_dump(mode="json"), status_code=422)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, error: Exception):
        log.error("请求处理失败 %s %s", request.method, request.url.path, exc_info=error)
        body = ApiResponse(code=500, message="服务暂时不可用，请稍后重试", data=None)
        return JSONResponse(body.model_dump(mode="json"), status_code=500)
