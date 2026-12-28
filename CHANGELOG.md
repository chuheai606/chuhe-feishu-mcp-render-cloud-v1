# 更新记录

## 本地部署版 V1.2

- 新增 `run_local.sh`：本地一键启动脚本，凭据全部从 macOS 钥匙串读取，不落盘。
  - `FEISHU_APP_SECRET` 取自钥匙串服务 `chuhe-feishu-app-secret`
  - `MCP_AUTH_TOKEN` 首次运行自动生成并存入钥匙串服务 `chuhe-feishu-mcp-auth-token`，后续复用
  - 默认监听 `127.0.0.1:8000`，可用 `HOST` / `PORT` 环境变量覆盖
- `.gitignore` 增加 `logs/`，本地运行日志不进入版本库。

## Render 云端部署版 V1.1.1

- `render.yaml` 新增 `PYTHON_VERSION=3.14.7`：锁定运行时版本，与本地验证环境（Python 3.14.7）完全一致，避免 Render 默认版本漂移导致依赖（pydantic-core、cryptography 等）出现二进制不匹配。
- 其余配置不变，构建命令仍为 `pip install -r requirements.txt`。

## Render 云端部署版 V1.1

- 修复 `FastMCP.streamable_http_app()` 参数错误：该方法在当前 MCP SDK 中只接受 `self`，不接受 `host`。
- 改为 `mcp.streamable_http_app()` 创建 Starlette ASGI 应用。
- 网络监听地址 `0.0.0.0` 和端口 `$PORT` 继续由 Uvicorn / Render Start Command 负责。
- 保留 `/mcp` Bearer Token 校验、`/healthz` 健康检查和本地 STDIO 默认启动方式。
