#!/usr/bin/env bash
# Ubuntu / Linux 运维脚本：start | stop | restart | status | logs
#
# 守护进程会自动：创建 venv、同步 requirements.txt、掉线重启、
#                收到 Webhook 发来的 SIGTERM 后由守护循环拉起新进程。
#
# 用法：
#   ./app.sh start         # 后台 nohup 启动（拉起守护循环）
#   ./app.sh stop          # 优雅停止守护进程 + 端口残留兜底
#   ./app.sh restart       # stop + start
#   ./app.sh status        # 守护进程 PID / 监听端口 / 健康检查
#   ./app.sh logs [-f]     # 查看 nohup 日志（加 -f 实时跟随）
#   PORT=8080 ./app.sh start
set -euo pipefail
cd "$(dirname "$0")"

# 自举到 bash：避免用户用 sh 执行导致 BASH_VERSION/source 等特性失效
[ -z "${BASH_VERSION:-}" ] && exec bash "$0" "$@"
command -v ss >/dev/null 2>&1 || command -v lsof >/dev/null 2>&1 || {
    echo "[错误] 缺少 ss 或 lsof，无法按端口管理进程。先执行: apt install -y lsof"
    exit 1
}

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"
VENV_DIR="${VENV_DIR:-venv}"
PY="$VENV_DIR/bin/python"
RUN_DIR=".run"
PID_FILE="$RUN_DIR/app.pid"           # 守护进程 PID（uvicorn 由守护进程拉起）
LOG_FILE="app.log"
REQ_HASH_FILE="$RUN_DIR/requirements.sha256"

mkdir -p "$RUN_DIR"

# ---------- 进程识别（统一用监听端口作为真相源） ----------
get_uvicorn_pids() {
    # ss 输出: Listen 0 511 0.0.0.0:8000 ... users:(("python",pid=12345,fd=5))
    local info pids=""
    info="$(ss -tlnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ p { print }' || true)"
    if [ -n "$info" ]; then
        pids="$(echo "$info" | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u | tr '\n' ' ')"
    fi
    if [ -z "$pids" ]; then
        pids="$(lsof -ti ":$PORT" 2>/dev/null | tr '\n' ' ')"
    fi
    echo "$pids"
}

get_guardian_pid() {
    [ -f "$PID_FILE" ] || return 1
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && echo "$pid"
}

wait_pids() {
    local pids="$1" seconds="${2:-3}" _ i alive
    for _ in $(seq 1 "$seconds"); do
        alive=""
        for i in $pids; do kill -0 "$i" 2>/dev/null && alive="$alive $i"; done
        [ -z "$alive" ] && return 0
        sleep 1
    done
    return 1
}

# ---------- 环境准备 ----------
prepare_env() {
    if [ ! -x "$PY" ]; then
        rm -rf "$VENV_DIR"
        echo "[信息] 未找到虚拟环境，正在创建 $VENV_DIR ..."
        if ! python3 -m venv "$VENV_DIR"; then
            echo "[错误] 创建虚拟环境失败。请先安装 venv 组件后重试："
            echo "       apt install -y python3-venv        # 系统默认 python3"
            echo "       apt install -y python3.14-venv     # 使用 Python 3.14"
            exit 1
        fi
    fi
    if [ ! -f .env ] && [ -f .env.example ]; then
        cp .env.example .env
        echo "[提示] 已根据 .env.example 生成 .env"
    fi
}

sync_deps() {
    local cur_hash
    cur_hash="$(sha256sum requirements.txt | awk '{print $1}')"
    if [ "$(cat "$REQ_HASH_FILE" 2>/dev/null || true)" = "$cur_hash" ]; then
        return 0
    fi
    echo "[信息] 依赖有更新，正在安装 requirements.txt ..."
    "$PY" -m pip install --upgrade pip >/dev/null
    "$PY" -m pip install -r requirements.txt
    echo "$cur_hash" > "$REQ_HASH_FILE"
}

# ---------- 守护循环（内部子命令，用户不要直接调用） ----------
run_guardian() {
    prepare_env
    local APP_PID=""
    on_exit() {
        trap - INT TERM
        echo; echo "[信息] 正在停止服务..."
        if [ -n "$APP_PID" ]; then
            kill -TERM "$APP_PID" 2>/dev/null || true
            wait "$APP_PID" 2>/dev/null || true
        fi
        # 兜底：任何残留的 uvicorn
        local p
        for p in $(get_uvicorn_pids); do kill -TERM "$p" 2>/dev/null || true; done
        sleep 1
        for p in $(get_uvicorn_pids); do kill -KILL "$p" 2>/dev/null || true; done
        rm -f "$PID_FILE"
        exit 0
    }
    trap on_exit INT TERM

    echo "========================================"
    echo " 页面地址: http://localhost:$PORT"
    echo " 接口文档: http://localhost:$PORT/docs"
    echo " 部署回调: POST /git"
    echo "========================================"

    while true; do
        sync_deps
        "$PY" -m uvicorn main:app --host "$HOST" --port "$PORT" &
        APP_PID=$!
        set +e
        wait "$APP_PID"
        local code=$?
        set -e
        echo "[信息] 进程已退出（code=$code），2 秒后重新启动..."
        sleep 2
    done
}

# ---------- 子命令 ----------
cmd_start() {
    if get_guardian_pid >/dev/null; then
        echo "[提示] 服务已在运行 (guardian=$(cat "$PID_FILE"), port=$PORT)"
        exit 0
    fi
    prepare_env
    nohup bash "$0" _guardian >"$LOG_FILE" 2>&1 &
    local pid=$!
    echo "$pid" > "$PID_FILE"
    sleep 1
    if kill -0 "$pid" 2>/dev/null; then
        echo "[成功] 已在后台启动 (guardian=$pid)"
        echo "       查看日志: tail -f $LOG_FILE"
        exit 0
    else
        echo "[错误] 守护进程启动失败，查看日志：tail -n 50 $LOG_FILE"
        rm -f "$PID_FILE"
        exit 1
    fi
}

cmd_stop() {
    local any=0
    local guardian
    guardian="$(get_guardian_pid || true)"
    if [ -n "$guardian" ]; then
        any=1
        echo "[信息] 停止守护进程 $guardian ..."
        kill -TERM "$guardian" 2>/dev/null || true
        wait_pids "$guardian" 5 || true
        kill -KILL "$guardian" 2>/dev/null || true
    fi
    # 兜底：即使不是本脚本启动的 uvicorn 也一并清理
    local pids p
    pids="$(get_uvicorn_pids)"
    if [ -n "$pids" ]; then
        any=1
        echo "[信息] 清理端口 $PORT 上残留进程: $pids"
        for p in $pids; do kill -TERM "$p" 2>/dev/null || true; done
        wait_pids "$pids" 3 || true
        for p in $pids; do kill -KILL "$p" 2>/dev/null || true; done
    fi
    rm -f "$PID_FILE"
    if [ $any -eq 0 ]; then
        echo "[提示] 服务未在运行"
    else
        echo "[成功] 已停止"
    fi
}

cmd_restart() {
    # 调用自己的 stop + start，各自走独立进程避免状态串扰
    bash "$0" stop
    sleep 1
    bash "$0" start
}

cmd_status() {
    local guardian uvicorns code
    guardian="$(get_guardian_pid || true)"
    uvicorns="$(get_uvicorn_pids)"
    echo "监听地址: $HOST:$PORT"
    echo "守护进程: ${guardian:-未运行}"
    echo "uvicorn : ${uvicorns:-未监听}"
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:$PORT/health" 2>/dev/null || true)"
    if [ "$code" = "200" ]; then
        echo "健康检查: ✅ HTTP 200"
    else
        echo "健康检查: ❌ ${code:-连接失败}"
    fi
}

cmd_logs() {
    if [ ! -f "$LOG_FILE" ]; then
        echo "[提示] 日志文件 $LOG_FILE 还没生成"
        exit 0
    fi
    if [ "${1:-}" = "-f" ]; then
        tail -f "$LOG_FILE"
    else
        tail -n 100 "$LOG_FILE"
    fi
}

# ---------- 入口分发 ----------
case "${1:-status}" in
    start)    cmd_start ;;
    stop)     cmd_stop ;;
    restart)  cmd_restart ;;
    status)   cmd_status ;;
    logs)     cmd_logs "${2:-}" ;;
    _guardian) run_guardian ;;
    *)
        echo "用法: $0 {start|stop|restart|status|logs}"
        exit 1
        ;;
esac
