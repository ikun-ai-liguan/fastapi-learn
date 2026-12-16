import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import models  # noqa: F401  确保模型在 create_all 前完成注册
from database import Base, SessionLocal, engine, ensure_schema, migrate_legacy_data
from llm_config import seed_from_env as seed_llm_providers
from rbac_seed import seed_rbac
from routers import admin, auth as auth_router, chat, data, todos, webhook
from seed import seed_if_empty

BASE_DIR = Path(__file__).resolve().parent
access_logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：建表 + 补旧库字段 + 初始化 RBAC + 首次运行写入示例数据
    Base.metadata.create_all(bind=engine)
    ensure_schema()
    with SessionLocal() as db:
        seed_rbac(db)
        migrate_legacy_data()  # 历史共享待办收归 admin，实现数据隔离
        seed_llm_providers(db)  # 首次启动从 .env 同步默认大模型配置
        seed_if_empty(db)
    yield


app = FastAPI(
    title="Demo App",
    version="1.0",
    description="FastAPI + SQLite + Jinja2 的待办事项示例",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    """静态资源走协商缓存：改了 JS/CSS 刷新即生效，不会一直用旧缓存。"""
    response = await call_next(request)
    if request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def request_logging(request: Request, call_next):
    """结构化访问日志：请求 id、方法、路径、状态码、耗时；响应头回传 X-Request-ID。

    只记录页面与 API 请求，静态资源不刷屏；日志写入 uvicorn 使用的 app.access logger。
    """
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    if not request.url.path.startswith("/static") and request.url.path != "/favicon.ico":
        access_logger.info(
            "request_id=%s method=%s path=%s status=%s duration_ms=%s",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
    return response

app.include_router(todos.router)
app.include_router(chat.router)
app.include_router(data.router)
app.include_router(auth_router.router)
app.include_router(admin.router)
app.include_router(webhook.router)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index(request: Request):
    """首页：待办事项管理页面"""
    return templates.TemplateResponse(request, "index.html", {"title": "待办事项"})


@app.get("/api/hello", tags=["基础"])
def hello():
    return {"message": "Hello Shanghai"}


@app.get("/health", tags=["基础"], summary="健康检查")
def health():
    return {"status": "ok"}

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """浏览器默认会请求 /favicon.ico，返回站点图标，避免 404 日志"""
    return FileResponse(
        BASE_DIR / "static" / "favicon.svg", media_type="image/svg+xml"
    )


if __name__ == "__main__":
    import os

    port = int(os.getenv("PORT", "8000"))
    # 云平台部署默认关闭 reload（单进程更省内存、避免文件监听）；本地开发可设 RELOAD=1
    reload = os.getenv("RELOAD", "0").lower() not in ("0", "false", "no")
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=reload)
