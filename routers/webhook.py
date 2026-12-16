"""部署 Webhook：代码推送 / PR 合并后自动拉取最新代码并重启服务。

代码平台配置的地址是 POST /git（与后台填写的 Webhook URL 保持一致）。
处理流程：
    1. git fetch origin
    2. git merge --ff-only origin/<DEPLOY_BRANCH>
    3. 代码有变化时给自身发 SIGTERM，由 start.sh 的守护循环拉起新进程

可选环境变量（写在 .env 或系统环境变量）：
    WEBHOOK_SECRET  校验令牌，为空则不校验（建议设置）
    DEPLOY_BRANCH   部署分支，默认 main
"""

from __future__ import annotations

import hmac
import logging
import os
import signal
import subprocess
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse

BASE_DIR = Path(__file__).resolve().parent.parent
# 挂到 uvicorn 的 logger 下，复用它的 handler，日志才会出现在控制台 / app.log
LOG = logging.getLogger("uvicorn.error").getChild("deploy")

router = APIRouter(tags=["部署"])

# 不同代码平台的令牌头
_TOKEN_HEADERS = (
    "x-gitlab-token",
    "x-gitee-token",
    "x-gitcode-token",
    "x-atomgit-token",
    "x-webhook-token",
)

# 不同代码平台的事件头
_EVENT_HEADERS = (
    "x-gitlab-event",
    "x-github-event",
    "x-gitee-event",
    "x-gitcode-event",
    "x-atomgit-event",
)


def _deploy_branch() -> str:
    return os.getenv("DEPLOY_BRANCH", "main").strip() or "main"


def _token_ok(request: Request) -> bool:
    secret = os.getenv("WEBHOOK_SECRET", "").strip()
    if not secret:
        return True
    provided = request.query_params.get("token", "")
    for name in _TOKEN_HEADERS:
        if request.headers.get(name):
            provided = request.headers[name]
            break
    if not provided:
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:]
    return hmac.compare_digest(provided, secret)


def _attrs(payload: dict) -> dict:
    attrs = payload.get("object_attributes")
    return attrs if isinstance(attrs, dict) else {}


def _event_type(request: Request, payload: dict) -> str | None:
    """识别 push / PR 合并事件，其他事件返回 None。"""
    header = " ".join(request.headers.get(h, "") for h in _EVENT_HEADERS).lower()
    kind = str(payload.get("object_kind") or payload.get("event_name") or "").lower()
    if "push" in header or kind == "push":
        return "push"
    if "merge" in header or "pull_request" in header or kind in (
        "merge_request",
        "pull_request",
    ):
        attrs = _attrs(payload)
        action = str(attrs.get("action") or payload.get("action") or "").lower()
        state = str(attrs.get("state") or payload.get("state") or "").lower()
        # 部分平台只在合并后发送事件，没有 action/state 时按合并处理
        if not action and not state:
            return "merge_request"
        if action in ("merge", "merged") or state == "merged":
            return "merge_request"
    return None


def _branch_of(event: str, payload: dict) -> str | None:
    if event == "push":
        ref = str(payload.get("ref") or "")
        if ref.startswith("refs/heads/"):
            return ref[len("refs/heads/"):]
        return ref or None
    attrs = _attrs(payload)
    branch = attrs.get("target_branch") or payload.get("target_branch")
    return str(branch) if branch else None


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    LOG.info("git %s", " ".join(args))
    return subprocess.run(
        ["git", *args], cwd=BASE_DIR, capture_output=True, text=True, timeout=300
    )


def _head() -> str:
    return _git("rev-parse", "HEAD").stdout.strip()


def _deploy(reason: str) -> None:
    """后台任务：拉取代码，有更新则结束当前进程，由 start.sh 拉起新进程。"""
    try:
        before = _head()
        fetch = _git("fetch", "origin")
        if fetch.returncode != 0:
            LOG.error("git fetch 失败：%s", fetch.stderr.strip())
            return
        branch = _deploy_branch()
        merge = _git("merge", "--ff-only", f"origin/{branch}")
        if merge.returncode != 0:
            LOG.error(
                "合并 origin/%s 失败（检查服务器仓库是否有本地改动）：%s",
                branch,
                merge.stderr.strip(),
            )
            return
        after = _head()
        if after == before:
            LOG.info("代码已是最新（%s），无需重启", after[:7])
            return
        changed = _git("diff", "--name-only", before, after).stdout.split()
        LOG.info(
            "代码更新 %s -> %s（%s），变更 %d 个文件，准备重启",
            before[:7],
            after[:7],
            reason,
            len(changed),
        )
        LOG.info("发送 SIGTERM，等待 start.sh 拉起新进程")
        os.kill(os.getpid(), signal.SIGTERM)
    except Exception:  # 后台任务异常不能抛回请求
        LOG.exception("自动部署失败")


@router.post("/git", summary="部署 Webhook：拉取代码并重启服务")
async def deploy_webhook(request: Request, background: BackgroundTasks):
    if not _token_ok(request):
        return JSONResponse({"ok": False, "message": "令牌校验失败"}, status_code=403)

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    event = _event_type(request, payload)
    if event is None:
        return {"ok": True, "message": "已忽略：非推送 / PR 合并事件"}

    branch = _branch_of(event, payload)
    if branch and branch != _deploy_branch():
        return {"ok": True, "message": f"已忽略：分支 {branch} 不参与部署"}

    background.add_task(_deploy, event)
    return {"ok": True, "message": "已开始拉取代码并重启", "event": event, "branch": branch}
