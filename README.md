# 楚鹤飞书知识库 MCP — Render 云端部署版

本包基于用户提供的 V2 源码制作，保留原有 9 个 Wiki / Docx 工具和飞书 API 客户端逻辑，增加 Render Streamable HTTP 入口。

**V1.3 重点：不再有「假成功」。** 旧版 `_unwrap_data` 会把结构异常（`None`、`{"result": null}`、`list`）静默吞成 `{}`，让人看到「成功但字段全空」。现在统一改为「结构不符就抛错」，错误信息带飞书的 `code` / `msg` / `x-tt-logid`。

## 两种运行方式

- **Mac 本地**：`python3 server.py`，默认 STDIO；`FEISHU_APP_SECRET` 未设置时继续从 macOS Keychain 读取。
- **Render 云端**：使用 `uvicorn server:app --host 0.0.0.0 --port $PORT`，MCP 地址为 `/mcp`，健康检查为 `/healthz`。

## Render 环境变量

在 Render Web Service → Environment 中设置：

| Key | Value |
|---|---|
| `FEISHU_APP_ID` | 现有飞书应用 App ID |
| `FEISHU_APP_SECRET` | 飞书应用 App Secret（仅填 Render，不要发给 ChatGPT） |
| `FEISHU_SPACE_ID` | 目标飞书知识空间 ID |
| `MCP_AUTH_TOKEN` | 自行生成的高强度随机访问令牌，与飞书 Secret 不同 |

`MCP_AUTH_TOKEN` 不可留空。所有 `/mcp` 请求都必须携带 `Authorization: Bearer <MCP_AUTH_TOKEN>`。`/healthz` 不需要令牌，仅返回非敏感健康状态。

## Render 设置

- Runtime: Python
- Root Directory: 留空（若仓库根目录就是本项目）
- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn server:app --host 0.0.0.0 --port $PORT`
- Instance Type: Free（如果当前账户仍提供免费实例）
- Health Check Path: `/healthz`

也可以使用本包的 `render.yaml` 创建 Blueprint；部署前仍需在 Render 控制台填入环境变量。

## 重要说明

1. `FEISHU_APP_SECRET` 用于服务端向飞书换取 `tenant_access_token`；`MCP_AUTH_TOKEN` 用于调用方访问本 MCP 服务，两者完全独立。
2. 本包不包含真实 App Secret、MCP Token 或 Tunnel 凭证。
3. Render Free 实例可能休眠、冷启动，适合验证与低频使用，不应视为无休眠生产服务。
4. 本包完成静态语法检查不代表已在 Render、飞书或 ChatGPT 端完成端到端验证。部署后还需验证健康检查、无令牌拒绝、有令牌列出工具、飞书读写权限。
5. MCP HTTP 使用官方 Python SDK 的 Streamable HTTP ASGI app；若后续锁定具体 SDK 版本，应在 Render 构建日志中确认依赖解析成功。

## 版本修复说明

当前 MCP SDK 的 `FastMCP.streamable_http_app()` 方法签名为 ` (self) -> Starlette`，因此应用创建时不传 `host`。`0.0.0.0` 和 `$PORT` 由 Uvicorn 启动命令设置。

详见 `CHANGELOG.md`。

## 本地快速检查

```bash
python3 -m py_compile config.py feishu_client.py server.py
python3 -m unittest discover -s tests -v                                  # 期望 21 passed
python3 -c "import server; print('MCP tools:', len(server.mcp._tool_manager.list_tools()))"   # 期望 9
```

## 云端本地模拟

```bash
export FEISHU_APP_ID='你的 App ID'
export FEISHU_APP_SECRET='你的 App Secret'
export FEISHU_SPACE_ID='你的知识空间 ID'
export MCP_AUTH_TOKEN='你的独立随机令牌'
export PORT=8000
uvicorn server:app --host 0.0.0.0 --port "$PORT"
```

```bash
curl http://127.0.0.1:8000/healthz
curl -i http://127.0.0.1:8000/mcp
```

第二条未带 Bearer Token 应返回 401；带正确 Token 后进入 MCP 协议处理。

## get_wiki_document 参数与返回值（V1.3）

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `document_id` | str | 必填 | docx 的 `obj_token`（推荐）；wiki 的 `node_token` 也能读，但返回的 `url` 未必是标准链接，此时返回体带 `warning`。也可直接粘贴文档 URL，自动提取末尾 ID。 |
| `include_blocks` | bool | `false` | 是否返回 Block 列表。长文档建议保持关闭，避免撑爆上下文。 |
| `max_blocks` | int | `200` | Block 上限，1–2000。超出时 `blocks_truncated=true`。 |

返回字段：`document_id`、`title`、`revision_id`、`metadata`、`content`、`content_length`、`url`，开启 blocks 时另有 `blocks`、`blocks_total`、`blocks_truncated`；传入 wiki 形态 token 时额外带 `warning`。

## 错误处理约定（V1.3）

- 飞书业务错误（`code != 0`）与 HTTP ≥400 一律抛 `RuntimeError`，消息含 `code` / `msg` / `x-tt-logid`。
- 响应缺 `code`、缺 `data`、`data` 为 `null`、`data` 非 dict —— 全部抛错，不再兜底成「空成功」。
- 重试只在网络异常 / 429 / 5xx 时计数；token 过期刷新不计入重试次数。
