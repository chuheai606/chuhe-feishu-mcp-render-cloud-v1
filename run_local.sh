#!/usr/bin/env bash
# 本地启动脚本：凭据从 macOS 钥匙串读取，不写入任何文件。
# 用法：./run_local.sh          （默认 127.0.0.1:8000）
#      HOST=0.0.0.0 PORT=8080 ./run_local.sh
set -euo pipefail
cd "$(dirname "$0")"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

# 飞书应用凭据
export FEISHU_APP_ID="${FEISHU_APP_ID:-cli_abbad55e0a78dbc9}"
export FEISHU_SPACE_ID="${FEISHU_SPACE_ID:-7723787979054910438}"
if [[ -z "${FEISHU_APP_SECRET:-}" ]]; then
  FEISHU_APP_SECRET="$(security find-generic-password -a "${USER}" -s chuhe-feishu-app-secret -w)"
  export FEISHU_APP_SECRET
fi

# MCP 调用令牌：首次运行自动生成并存入钥匙串，后续复用
if [[ -z "${MCP_AUTH_TOKEN:-}" ]]; then
  if security find-generic-password -a "${USER}" -s chuhe-feishu-mcp-auth-token -w >/dev/null 2>&1; then
    MCP_AUTH_TOKEN="$(security find-generic-password -a "${USER}" -s chuhe-feishu-mcp-auth-token -w)"
  else
    MCP_AUTH_TOKEN="$(./.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
    security add-generic-password -a "${USER}" -s chuhe-feishu-mcp-auth-token -w "${MCP_AUTH_TOKEN}" -U
  fi
  export MCP_AUTH_TOKEN
fi

echo "[run_local] http://${HOST}:${PORT}  /healthz  /mcp"
exec ./.venv/bin/uvicorn server:app --host "${HOST}" --port "${PORT}"
