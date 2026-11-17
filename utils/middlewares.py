import re
from typing import Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from jose import JWTError, jwt

from config import settings


async def verify_token(request: Request, call_next: Callable) -> Response:
    # 登录、文档和静态文件等白名单路径直接交给后续处理。
    if any(re.match(pattern, request.url.path) for pattern in settings.WHITE_LIST):
        return await call_next(request)

    auth_error = JSONResponse(
        {'detail': '登录已失效，请重新登录。'},
        status_code=401,
        headers={'WWW-Authenticate': 'Bearer'},
    )
    authorization = request.headers.get('Authorization', '').split()
    if len(authorization) != 2 or authorization[0].lower() != 'bearer':
        return auth_error

    try:
        # 验证 JWT 的签名和有效期，再按现有的 ID:用户名 格式拆出账号信息。
        claims = jwt.decode(
            authorization[1], settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM],
            options={'require_exp': True, 'require_sub': True},
        )
        account_id, username = claims['sub'].split(':', 1)
        user_id = int(account_id)
    except (JWTError, ValueError):
        return auth_error
    if user_id <= 0 or not username:
        return auth_error

    # 把已验证的身份挂在本次请求上，供会话路由读取。
    request.state.user_id = user_id
    request.state.username = username
    return await call_next(request)


def init_middleware(app: FastAPI) -> None:
    app.middleware('http')(verify_token)
