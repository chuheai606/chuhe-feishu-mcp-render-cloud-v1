# -*- coding: utf-8 -*-
"""
楚鹤飞书知识库 MCP 服务。

工具清单：
1. list_wiki_spaces
2. list_wiki_nodes
3. create_wiki_node
4. batch_create_wiki_nodes
5. verify_wiki_nodes
6. create_wiki_document
7. get_wiki_document
8. update_wiki_document
9. append_wiki_document

文档正文使用新版 Docx Block API；创建后使用 Wiki move_docs_to_wiki 挂载。
"""
from __future__ import annotations

import hmac
import json
import os
import re
import time
import uuid
from typing import Any

from mcp.server.fastmcp import FastMCP

from config import SPACE_ID
from feishu_client import feishu

mcp = FastMCP("楚鹤飞书知识库")

DEFAULT_PARENT_NODE_TOKEN = "Z3Z7wj8kfi4VyJkQFtYcN856n0d"
SUPPORTED_CREATE_OBJ_TYPE = "docx"
DOCX_PAGE_SIZE = 500
DOCX_CREATE_BATCH_SIZE = 50
DOCX_EDIT_INTERVAL_SECONDS = 0.36


def _expect_dict(value: Any, context: str = "飞书返回") -> dict:
    """
    严格校验飞书返回值：必须是 dict，否则立即抛错。

    这里刻意不做任何静默降级（旧实现会把 None / list 变成 {}），
    避免接口字段变更或返回空 data 时，上层拿到"看起来成功但全空"的结果。
    """
    if not isinstance(value, dict):
        raise RuntimeError(
            f"{context}结构异常：期望 dict，实际为 {type(value).__name__}；"
            f"原始值={str(value)[:300]}"
        )
    return value


def _require_field(payload: dict, field: str, context: str) -> Any:
    """要求字段必须存在，避免关键字段缺失时静默返回 None。"""
    if field not in payload:
        raise RuntimeError(
            f"{context}缺少必需字段 {field}；实际字段={list(payload.keys())[:20]}"
        )
    return payload[field]


WIKI_NODE_TOKEN_PREFIXES = ("wik", "wikcn")


def _normalize_document_id(document_id: str) -> tuple[str, str]:
    """
    归一化文档 ID，并返回 (token, warning)。

    - 支持直接粘贴文档 URL，自动取出末尾 ID；
    - 实测飞书的 docx 读取接口对 wiki node_token 也能返回内容（内部做了别名解析），
      因此这里不阻断，只给一条提示：只有传 obj_token 时返回的 url 才是标准 docx 链接。
    """
    raw = _validate_text(document_id, "document_id", 2048).strip()
    if not raw:
        raise ValueError("document_id 不能为空。")

    token = re.split(r"[?#]", raw)[0].rstrip("/")
    if "/" in token:
        token = token.rsplit("/", 1)[-1]
    if not token:
        raise ValueError(f"document_id 无法解析出有效 ID：{raw}")

    warning = ""
    if token.startswith(WIKI_NODE_TOKEN_PREFIXES):
        warning = (
            "document_id 疑似 wiki 的 node_token。飞书读取接口可以接受它，"
            "但返回的 url 只有传 docx obj_token 时才是标准文档链接；"
            "如需正确链接，请先用 list_wiki_nodes 取该节点的 obj_token。"
        )
    return token, warning


def _validate_text(value: str, field_name: str, max_length: int = 1_000_000) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} 必须是字符串。")
    if len(value) > max_length:
        raise ValueError(f"{field_name} 长度不能超过 {max_length} 个字符。")
    return value


def _list_children(
    space_id: str,
    parent_node_token: str,
    page_size: int = 50,
) -> list[dict]:
    items: list[dict] = []
    page_token = ""
    safe_page_size = min(max(int(page_size), 1), 50)

    while True:
        params: dict[str, Any] = {"page_size": safe_page_size}
        if parent_node_token:
            params["parent_node_token"] = parent_node_token
        if page_token:
            params["page_token"] = page_token

        data = _expect_dict(
            feishu.request(
                "GET",
                f"/wiki/v2/spaces/{space_id}/nodes",
                params=params,
            )
        )
        page_items = data.get("items", [])
        if isinstance(page_items, list):
            items.extend(item for item in page_items if isinstance(item, dict))

        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
        if not page_token:
            raise RuntimeError("飞书返回 has_more=true，但没有 page_token；已停止分页。")
    return items


def _create_docx_node(space_id: str, parent_node_token: str, title: str) -> dict:
    body = {
        "obj_type": SUPPORTED_CREATE_OBJ_TYPE,
        "parent_node_token": parent_node_token,
        "node_type": "origin",
        "title": title,
    }
    return _expect_dict(
        feishu.request(
            "POST",
            f"/wiki/v2/spaces/{space_id}/nodes",
            json=body,
        )
    )


def _markdown_to_blocks(content: str) -> list[dict]:
    """将常见 Markdown 行结构转成新版 Docx Block；不支持的语法按普通文本保留。"""
    content = _validate_text(content, "content")
    blocks: list[dict] = []

    def make_text_block(block_type: int, field: str, text: str) -> dict:
        return {
            "block_type": block_type,
            field: {
                "elements": [{"text_run": {"content": text}}],
                "style": {},
            },
        }

    in_code = False
    code_lines: list[str] = []

    for raw_line in content.splitlines():
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            if not in_code:
                in_code = True
                code_lines = []
            else:
                blocks.append(make_text_block(14, "code", "\n".join(code_lines)))
                in_code = False
            continue

        if in_code:
            code_lines.append(line)
            continue

        if not line.strip():
            continue

        heading = re.match(r"^(#{1,9})\s+(.+)$", line)
        if heading:
            level = len(heading.group(1))
            blocks.append(
                make_text_block(level + 2, f"heading{level}", heading.group(2).strip())
            )
            continue

        bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
        if bullet:
            blocks.append(make_text_block(12, "bullet", bullet.group(1)))
            continue

        ordered = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        if ordered:
            blocks.append(make_text_block(13, "ordered", ordered.group(1)))
            continue

        quote = re.match(r"^\s*>\s?(.*)$", line)
        if quote:
            blocks.append(make_text_block(15, "quote", quote.group(1)))
            continue

        blocks.append(make_text_block(2, "text", line))

    if in_code and code_lines:
        blocks.append(make_text_block(14, "code", "\n".join(code_lines)))

    return blocks


def _create_docx_blocks(document_id: str, content: str) -> dict:
    blocks = _markdown_to_blocks(content)
    created: list[dict] = []
    if not blocks:
        return {"created_count": 0, "children": []}

    for offset in range(0, len(blocks), DOCX_CREATE_BATCH_SIZE):
        batch = blocks[offset:offset + DOCX_CREATE_BATCH_SIZE]
        result = _expect_dict(
            feishu.request(
                "POST",
                f"/docx/v1/documents/{document_id}/blocks/{document_id}/children",
                params={
                    "document_revision_id": -1,
                    "client_token": str(uuid.uuid4()),
                },
                json={"index": -1, "children": batch},
            )
        )
        created.extend(result.get("children", []))
        if offset + DOCX_CREATE_BATCH_SIZE < len(blocks):
            time.sleep(DOCX_EDIT_INTERVAL_SECONDS)

    return {"created_count": len(created), "children": created}


def _get_root_children(document_id: str) -> list[dict]:
    items: list[dict] = []
    page_token = ""
    while True:
        params: dict[str, Any] = {
            "page_size": DOCX_PAGE_SIZE,
            "document_revision_id": -1,
        }
        if page_token:
            params["page_token"] = page_token
        data = _expect_dict(
            feishu.request(
                "GET",
                f"/docx/v1/documents/{document_id}/blocks/{document_id}/children",
                params=params,
            )
        )
        page_items = data.get("items", [])
        if not isinstance(page_items, list):
            raise RuntimeError("获取文档根节点子块失败：响应缺少 items 列表。")
        items.extend(item for item in page_items if isinstance(item, dict))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
        if not page_token:
            raise RuntimeError("根节点子块分页返回 has_more=true 但 page_token 为空。")
    return items


def _get_all_docx_blocks(document_id: str) -> list[dict]:
    items: list[dict] = []
    page_token = ""
    while True:
        params: dict[str, Any] = {
            "page_size": DOCX_PAGE_SIZE,
            "document_revision_id": -1,
        }
        if page_token:
            params["page_token"] = page_token
        data = _expect_dict(
            feishu.request(
                "GET",
                f"/docx/v1/documents/{document_id}/blocks",
                params=params,
            )
        )
        page_items = data.get("items", [])
        if isinstance(page_items, list):
            items.extend(item for item in page_items if isinstance(item, dict))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
        if not page_token:
            raise RuntimeError("获取文档块分页时 has_more=true 但 page_token 为空。")
    return items


def _delete_root_children(document_id: str, count: int) -> dict:
    if count <= 0:
        return {"deleted_count": 0}
    result = _expect_dict(
        feishu.request(
            "DELETE",
            f"/docx/v1/documents/{document_id}/blocks/{document_id}/children/batch_delete",
            params={"document_revision_id": -1, "client_token": str(uuid.uuid4())},
            json={"start_index": 0, "end_index": count},
        )
    )
    return {"deleted_count": count, "result": result}


def _wiki_doc_url(document_id: str) -> str:
    return f"https://feishu.cn/docx/{document_id}"


@mcp.tool()
def list_wiki_spaces(page_size: int = 50, page_token: str = "") -> dict:
    """列出当前飞书应用有权访问的知识空间。"""
    params = {"page_size": min(max(int(page_size), 1), 100)}
    if page_token:
        params["page_token"] = page_token
    return feishu.request("GET", "/wiki/v2/spaces", params=params)


@mcp.tool()
def list_wiki_nodes(
    space_id: str = SPACE_ID,
    parent_node_token: str = "",
    page_size: int = 50,
    page_token: str = "",
) -> dict:
    """列出知识空间节点，支持父节点筛选和分页。"""
    params: dict[str, Any] = {"page_size": min(max(int(page_size), 1), 50)}
    if parent_node_token:
        params["parent_node_token"] = parent_node_token
    if page_token:
        params["page_token"] = page_token
    return feishu.request("GET", f"/wiki/v2/spaces/{space_id}/nodes", params=params)


@mcp.tool()
def create_wiki_node(
    title: str,
    space_id: str = SPACE_ID,
    parent_node_token: str = DEFAULT_PARENT_NODE_TOKEN,
) -> dict:
    """创建一个 Wiki docx 分类页面；同一父节点同名页面自动跳过。"""
    clean_title = _validate_text(title, "title", 800).strip()
    if not clean_title:
        raise ValueError("title 不能为空。")

    for node in _list_children(space_id, parent_node_token):
        if str(node.get("title", "")).strip() == clean_title:
            return {
                "status": "skipped",
                "reason": "同一父节点下已存在同名节点",
                "title": clean_title,
                "node_token": node.get("node_token"),
                "obj_token": node.get("obj_token"),
                "url": node.get("url"),
            }

    created = _create_docx_node(space_id, parent_node_token, clean_title)
    node = created.get("node", created)
    return {
        "status": "created",
        "title": node.get("title", clean_title),
        "node_token": node.get("node_token"),
        "obj_token": node.get("obj_token"),
        "obj_type": node.get("obj_type", SUPPORTED_CREATE_OBJ_TYPE),
        "url": node.get("url"),
        "raw": created,
    }


@mcp.tool()
def batch_create_wiki_nodes(
    titles: list[str],
    space_id: str = SPACE_ID,
    parent_node_token: str = DEFAULT_PARENT_NODE_TOKEN,
) -> dict:
    """幂等批量创建同一父节点下的 Wiki 页面，逐项创建并回读校验。"""
    if not titles:
        raise ValueError("titles 不能为空。")

    results: list[dict] = []
    errors: list[dict] = []
    for raw_title in titles:
        title = str(raw_title).strip()
        if not title:
            results.append({"status": "invalid", "title": raw_title, "reason": "标题为空"})
            continue
        try:
            result = create_wiki_node(title, space_id, parent_node_token)
            children = _list_children(space_id, parent_node_token)
            verified = next(
                (item for item in children if str(item.get("title", "")).strip() == title),
                None,
            )
            if not verified:
                raise RuntimeError(f"操作后未查到目标节点：{title}")
            result["verified"] = True
            result["node_token"] = verified.get("node_token", result.get("node_token"))
            result["url"] = verified.get("url", result.get("url"))
            results.append(result)
        except Exception as exc:
            errors.append({"title": title, "error": str(exc)})
            break

    return {
        "space_id": space_id,
        "parent_node_token": parent_node_token,
        "requested_count": len(titles),
        "processed_count": len(results),
        "results": results,
        "errors": errors,
        "stopped_on_error": bool(errors),
    }


@mcp.tool()
def verify_wiki_nodes(
    titles: list[str],
    space_id: str = SPACE_ID,
    parent_node_token: str = DEFAULT_PARENT_NODE_TOKEN,
) -> dict:
    """核验指定标题是否存在于指定父节点下。"""
    if not titles:
        raise ValueError("titles 不能为空。")
    children = _list_children(space_id, parent_node_token)
    by_title = {str(node.get("title", "")).strip(): node for node in children}
    results = []
    for raw_title in titles:
        title = str(raw_title).strip()
        node = by_title.get(title)
        results.append({
            "title": title,
            "exists": node is not None,
            "node_token": node.get("node_token") if node else None,
            "obj_token": node.get("obj_token") if node else None,
            "url": node.get("url") if node else None,
            "obj_type": node.get("obj_type") if node else None,
        })
    return {
        "space_id": space_id,
        "parent_node_token": parent_node_token,
        "total_checked": len(results),
        "found_count": sum(1 for item in results if item["exists"]),
        "missing_count": sum(1 for item in results if not item["exists"]),
        "results": results,
    }


@mcp.tool()
def create_wiki_document(
    title: str,
    content: str = "",
    space_id: str = SPACE_ID,
    parent_node_token: str = DEFAULT_PARENT_NODE_TOKEN,
) -> dict:
    """
    创建新版 Docx 文档，写入可选正文，再挂载到指定 Wiki 父节点。
    注意：move_docs_to_wiki 会将文档移动到知识库并继承父节点权限。
    """
    clean_title = _validate_text(title, "title", 800).strip()
    clean_content = _validate_text(content, "content")
    if not clean_title:
        raise ValueError("title 不能为空。")

    existing = next(
        (
            node for node in _list_children(space_id, parent_node_token)
            if str(node.get("title", "")).strip() == clean_title
        ),
        None,
    )
    if existing:
        return {
            "status": "skipped",
            "reason": "目标父节点下已存在同名页面",
            "title": clean_title,
            "node_token": existing.get("node_token"),
            "document_id": existing.get("obj_token"),
            "url": existing.get("url"),
        }

    created = _expect_dict(
        feishu.request(
            "POST",
            "/docx/v1/documents",
            json={"title": clean_title},
        )
    )
    document = created.get("document", created)
    document_id = document.get("document_id")
    if not document_id:
        raise RuntimeError(f"文档创建响应缺少 document_id：{created}")

    content_result = _create_docx_blocks(document_id, clean_content) if clean_content else {
        "created_count": 0, "children": []
    }

    try:
        mounted = _expect_dict(
            feishu.request(
                "POST",
                f"/wiki/v2/spaces/{space_id}/nodes/move_docs_to_wiki",
                json={
                    "obj_token": document_id,
                    "obj_type": "docx",
                    "parent_wiki_token": parent_node_token,
                },
            )
        )
    except Exception as exc:
        return {
            "status": "document_created_but_mount_failed",
            "title": clean_title,
            "document_id": document_id,
            "url": _wiki_doc_url(document_id),
            "content_created_count": content_result["created_count"],
            "mount_error": str(exc),
            "recovery": "文档已创建在云空间，请检查应用权限后再执行挂载；不要重复创建同名文档。",
        }

    return {
        "status": "mounted" if mounted.get("wiki_token") else "mount_pending",
        "title": clean_title,
        "document_id": document_id,
        "node_token": mounted.get("wiki_token"),
        "task_id": mounted.get("task_id"),
        "url": _wiki_doc_url(document_id),
        "content_created_count": content_result["created_count"],
        "mount_result": mounted,
    }


@mcp.tool()
def get_wiki_document(
    document_id: str,
    include_blocks: bool = False,
    max_blocks: int = 200,
) -> dict:
    """
    读取新版 Docx 文档元数据与纯文本内容；可选返回 Block 列表。

    参数说明：
    - document_id：docx 的 obj_token（推荐，返回的 url 才是标准文档链接），
      或 wiki 的 node_token（可读，但 url 可能不是标准 docx 链接，此时返回体带 warning）。
      也可以直接粘贴文档 URL，会自动提取末尾 ID。
    - include_blocks：默认 False。开启后返回 Block 列表，最多 max_blocks 条，避免长文档撑爆上下文。
    - max_blocks：Block 返回上限，1–2000，默认 200。
    """
    clean_id, id_warning = _normalize_document_id(document_id)

    try:
        metadata_raw = feishu.request("GET", f"/docx/v1/documents/{clean_id}")
    except RuntimeError as exc:
        # 飞书对非法 ID 只回 field validation failed，这里补上可操作的提示
        if "99992402" in str(exc) or "field validation" in str(exc):
            raise RuntimeError(
                f"读取文档失败，document_id={clean_id} 未通过飞书校验。"
                "请确认它是 docx 的 obj_token 或 wiki 的 node_token（可从 list_wiki_nodes 获取），"
                f"不要传标题类文本。原始错误：{exc}"
            ) from exc
        raise

    metadata = _expect_dict(metadata_raw, "文档元数据")
    document_meta = _require_field(metadata, "document", "文档元数据")
    if not isinstance(document_meta, dict):
        raise RuntimeError(
            f"文档元数据字段 document 类型异常：{type(document_meta).__name__}；"
            f"原始值={str(document_meta)[:300]}"
        )

    raw_content = _expect_dict(
        feishu.request("GET", f"/docx/v1/documents/{clean_id}/raw_content"),
        "文档纯文本",
    )
    content = _require_field(raw_content, "content", "文档纯文本")
    if not isinstance(content, str):
        raise RuntimeError(
            f"文档纯文本字段 content 类型异常：{type(content).__name__}"
        )

    result = {
        "document_id": clean_id,
        "title": document_meta.get("title"),
        "revision_id": document_meta.get("revision_id"),
        "metadata": document_meta,
        "content": content,
        "content_length": len(content),
        "url": _wiki_doc_url(clean_id),
    }
    if id_warning:
        result["warning"] = id_warning

    if include_blocks:
        safe_limit = min(max(int(max_blocks), 1), 2000)
        blocks = _get_all_docx_blocks(clean_id)
        result["blocks_total"] = len(blocks)
        result["blocks_truncated"] = len(blocks) > safe_limit
        result["blocks"] = blocks[:safe_limit]
    return result



@mcp.tool()
def update_wiki_document(
    document_id: str,
    content: str,
    confirm_replace: bool = False,
    new_title: str = "",
) -> dict:
    """
    用新正文替换文档根节点下的现有内容。
    必须显式设置 confirm_replace=true。先追加新内容，成功后才删除旧内容；
    若删除旧内容失败，会保留新旧两份内容并返回异常，避免先删后写造成内容丢失。
    可选 new_title 同时更新文档标题。
    """
    clean_id = _validate_text(document_id, "document_id", 256).strip()
    clean_content = _validate_text(content, "content")
    if not clean_id:
        raise ValueError("document_id 不能为空。")
    if confirm_replace is not True:
        raise ValueError(
            "此操作会替换文档正文。请确认备份后，将 confirm_replace 显式设置为 true。"
        )
    if not clean_content.strip():
        raise ValueError("content 不能为空；本工具不提供清空整篇文档的操作。")

    old_children = _get_root_children(clean_id)
    old_count = len(old_children)

    new_result = _create_docx_blocks(clean_id, clean_content) if clean_content else {
        "created_count": 0, "children": []
    }

    delete_result = _delete_root_children(clean_id, old_count)

    title_result = None
    clean_title = str(new_title).strip()
    if clean_title:
        _validate_text(clean_title, "new_title", 800)
        title_result = _expect_dict(
            feishu.request(
                "PATCH",
                f"/docx/v1/documents/{clean_id}/blocks/{clean_id}",
                params={"document_revision_id": -1, "client_token": str(uuid.uuid4())},
                json={
                    "update_text_elements": {
                        "elements": [{"text_run": {"content": clean_title}}]
                    }
                },
            )
        )

    return {
        "status": "updated",
        "document_id": clean_id,
        "url": _wiki_doc_url(clean_id),
        "old_top_level_block_count": old_count,
        "new_block_count": new_result["created_count"],
        "deleted_old_block_count": delete_result["deleted_count"],
        "title_updated": bool(title_result is not None),
        "title_result": title_result,
    }


@mcp.tool()
def append_wiki_document(document_id: str, content: str) -> dict:
    """将 Markdown/纯文本内容追加到新版 Docx 文档末尾，不覆盖已有内容。"""
    clean_id = _validate_text(document_id, "document_id", 256).strip()
    clean_content = _validate_text(content, "content")
    if not clean_id:
        raise ValueError("document_id 不能为空。")
    result = _create_docx_blocks(clean_id, clean_content)
    return {
        "status": "appended",
        "document_id": clean_id,
        "url": _wiki_doc_url(clean_id),
        "created_count": result["created_count"],
        "blocks": result["children"],
    }


class RenderAuthAndHealthMiddleware:
    """ASGI 边界层：健康检查公开，MCP 路由必须使用独立 Bearer Token。"""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()

        if path in ("/healthz", "/healthz/") and method == "GET":
            body = json.dumps({"status": "ok", "service": "chuhe-feishu-mcp"}).encode("utf-8")
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                    (b"content-length", str(len(body)).encode("ascii"))]})
            await send({"type": "http.response.body", "body": body})
            return

        if path == "/mcp" or path.startswith("/mcp/"):
            expected = os.getenv("MCP_AUTH_TOKEN", "").strip()
            if not expected:
                await self._respond(send, 503, {"error": "MCP_AUTH_TOKEN is not configured"})
                return
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            supplied = headers.get(b"authorization", b"").decode("latin-1").strip()
            valid = supplied.startswith("Bearer ") and hmac.compare_digest(supplied[7:].strip(), expected)
            if not valid:
                await self._respond(send, 401, {"error": "Unauthorized"}, [(b"www-authenticate", b"Bearer")])
                return

        await self.app(scope, receive, send)

    @staticmethod
    async def _respond(send, status, payload, extra_headers=None):
        body = json.dumps(payload).encode("utf-8")
        headers = [(b"content-type", b"application/json; charset=utf-8"),
                   (b"content-length", str(len(body)).encode("ascii"))]
        if extra_headers:
            headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


# Streamable HTTP ASGI 应用由 MCP SDK 创建；监听地址由 Uvicorn 配置。
# Render TLS 由平台终止，MCP_AUTH_TOKEN 在 ASGI 边界处校验。
_http_app = mcp.streamable_http_app()
app = RenderAuthAndHealthMiddleware(_http_app)


if __name__ == "__main__":
    # 默认保持本地 STDIO 行为；设置 MCP_TRANSPORT=http 时可手动启动 HTTP。
    if os.getenv("MCP_TRANSPORT", "stdio").lower() in ("http", "streamable-http"):
        import uvicorn
        uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
    else:
        mcp.run()
