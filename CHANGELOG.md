# 更新记录

## 本地部署版 V1.3（错误不再被吞）

本次针对三个位置的审查结论做修复，核心目标是消除"假成功"。

### `_unwrap_data` 的静默降级（根因）
- 旧实现是二次解包：`{"code":0,"msg":"ok"}` 原样返回、`{"result":None}` 返回 `None`、`None` 或 `list` 返回 `{}`。结果是"结构异常"被吞掉，上游看到的是"成功但字段全空"。
- 改为 `_expect_dict(value, context)`：非 dict 直接抛 `RuntimeError` 并带上原始值片段；全量替换 11 个调用点。
- 新增 `_require_field(container, key, context)`：字段缺失就报错，不再 `.get(key, 默认值)` 兜底。

### `feishu_client.py` 的请求与解析
- `request()` 重写为显式循环：`attempt` 只在**网络异常 / 429 / 5xx** 时自增，token 刷新走 `continue` 不消耗重试配额（旧实现共用计数，刷新后容易误判失败）。
- `payload.get("code", 0)` → 缺 `code` 直接报错（旧实现把缺字段当成功码 0）。
- 缺 `data` 报错、`data is None` 报错；非 dict 的 `data` **原样返回**，不再被包成 `{"result": ...}` 静默改结构。
- 返回类型由 `dict` 改为 `Any`，反映真实返回值。
- `INVALID_TOKEN_CODES` 增加 `99991661`（Access token invalid）。
- 错误信息统一带 `code` / `msg` / `x-tt-logid`，便于对照飞书开放平台日志。

### `server.py` 的 `get_wiki_document`
- 新增 `max_blocks: int = 200`，`include_blocks` 默认改为 `False`：长文档不再一次性灌满上下文。
- 返回结构补齐 `title` / `revision_id` / `content_length`；开启 blocks 时返回 `blocks_total` / `blocks_truncated` 截断标记。
- 元数据与正文严格校验：`document` 非 dict、`content` 非 str 均直接报错。
- 新增 `_normalize_document_id()`：支持粘贴文档 URL 自动提取 ID；空 ID 报错。
- **实测修正**：飞书 docx 读取接口对 wiki 的 `node_token` 也能返回内容（内部做别名解析），因此改为**不阻断**，只在 token 疑似 wiki 时返回 `warning` 字段，提示只有 `obj_token` 才拼得出标准文档链接。原先"硬拒绝 node_token"的设计是错的。
- `99992402`（字段校验失败）错误补上可操作提示。

### 测试
- 新增 `tests/test_error_handling.py`：覆盖 code 缺失、data 缺失、`data=None`、非 dict 透传、5xx 退避、token 刷新不消耗配额、非法令牌码、ID 归一化与 URL 提取等 18 个用例。
- 全部测试：**21 passed**。
- 真实回归：obj_token 与 node_token 读取同一文档，`content_length` 均为 13；伪造 ID 报 `99992402` 并带提示；`include_blocks=True, max_blocks=3` 时 `blocks_total=1 / truncated=False`。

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
