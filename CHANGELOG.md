# 更新记录

## Render 云端部署版 V1.1

- 修复 `FastMCP.streamable_http_app()` 参数错误：该方法在当前 MCP SDK 中只接受 `self`，不接受 `host`。
- 改为 `mcp.streamable_http_app()` 创建 Starlette ASGI 应用。
- 网络监听地址 `0.0.0.0` 和端口 `$PORT` 继续由 Uvicorn / Render Start Command 负责。
- 保留 `/mcp` Bearer Token 校验、`/healthz` 健康检查和本地 STDIO 默认启动方式。
