#!/usr/bin/env bash
# 旧入口，保留以兼容历史用法；转发到 app.sh 的 start 子命令。
# 若传入参数（如 stop / restart / status），也一并透传给 app.sh。
cd "$(dirname "$0")"
exec bash "$(dirname "$0")/app.sh" "${1:-start}" "${@:2}"
