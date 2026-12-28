# -*- coding: utf-8 -*-
"""飞书 OpenAPI HTTP 客户端，支持 Token 缓存、限流退避和错误诊断。"""
import time
from typing import Any, Optional

import requests

from config import APP_ID, get_app_secret

BASE_URL = "https://open.feishu.cn/open-apis"
RETRYABLE_HTTP_STATUS = {429, 500, 502, 503, 504}
INVALID_TOKEN_CODES = {99991661, 99991663, 99991668}


class FeishuClient:
    def __init__(self, timeout: int = 30, max_retries: int = 3):
        self._token: Optional[str] = None
        self._token_expire_at = 0.0
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()

    def _clear_token(self) -> None:
        self._token = None
        self._token_expire_at = 0.0

    def get_tenant_access_token(self) -> str:
        if self._token and time.time() < self._token_expire_at:
            return self._token

        response = self.session.post(
            f"{BASE_URL}/auth/v3/tenant_access_token/internal",
            json={"app_id": APP_ID, "app_secret": get_app_secret()},
            timeout=20,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"飞书认证接口返回非 JSON 响应，HTTP {response.status_code}"
            ) from exc

        if response.status_code >= 400 or payload.get("code", 0) != 0:
            raise RuntimeError(
                "飞书认证失败："
                f"HTTP {response.status_code}，"
                f"code={payload.get('code')}，msg={payload.get('msg', response.text[:500])}"
            )

        token = payload.get("tenant_access_token")
        if not token:
            raise RuntimeError("飞书认证响应缺少 tenant_access_token。")

        self._token = token
        expire = int(payload.get("expire", 7200))
        self._token_expire_at = time.time() + max(60, expire - 300)
        return token

    @staticmethod
    def _response_error(response: requests.Response, payload: Any = None) -> RuntimeError:
        request_id = (
            response.headers.get("x-tt-logid")
            or response.headers.get("X-Tt-Logid")
            or response.headers.get("x-request-id")
            or "unknown"
        )
        if isinstance(payload, dict):
            code = payload.get("code", "unknown")
            message = payload.get("msg") or payload.get("message") or response.text[:800]
        else:
            code = "unknown"
            message = response.text[:800]
        return RuntimeError(
            f"飞书 API 请求失败：HTTP {response.status_code}，"
            f"code={code}，message={message}，request_id={request_id}"
        )

    def request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        json: Optional[dict] = None,
    ) -> Any:
        """
        调用飞书 API，返回响应体的 data 字段（原样返回，不做包裹改写）。

        语义约定：
        - HTTP 429/5xx、网络异常：指数退避重试，最多 max_retries 次；
        - 401 或 token 失效码：清缓存并重取 token 重试一次，**不占用** max_retries 配额；
        - 响应缺少 code 字段、缺少 data、data 为 null：直接抛错，绝不静默降级；
        - HTTP 4xx 或 code != 0：抛出带 code / msg / request_id 的 RuntimeError。
        """
        url = f"{BASE_URL}{path}"
        token_refreshed = False
        attempt = 0
        last_error: Optional[BaseException] = None

        while attempt <= self.max_retries:
            token = self.get_tenant_access_token()
            try:
                response = self.session.request(
                    method=method.upper(),
                    url=url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=utf-8",
                    },
                    params=params,
                    json=json,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    raise RuntimeError(f"请求飞书 API 网络失败：{exc}") from exc
                time.sleep(min(8.0, 0.5 * (2 ** attempt)))
                attempt += 1
                continue

            try:
                payload = response.json()
            except ValueError:
                payload = None

            api_code = payload.get("code") if isinstance(payload, dict) else None

            # Token 失效：刷新后重试，且不消耗业务重试次数
            if (response.status_code == 401 or api_code in INVALID_TOKEN_CODES) and not token_refreshed:
                self._clear_token()
                token_refreshed = True
                last_error = self._response_error(response, payload)
                continue

            if response.status_code in RETRYABLE_HTTP_STATUS:
                last_error = self._response_error(response, payload)
                if attempt >= self.max_retries:
                    raise last_error
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else 0.5 * (2 ** attempt)
                except ValueError:
                    delay = 0.5 * (2 ** attempt)
                time.sleep(min(12.0, max(0.2, delay)))
                attempt += 1
                continue

            if response.status_code >= 400:
                raise self._response_error(response, payload)

            if not isinstance(payload, dict):
                raise RuntimeError(
                    f"飞书 API 返回非 JSON 响应：HTTP {response.status_code}"
                )

            if "code" not in payload:
                raise RuntimeError(
                    f"飞书 API 响应缺少 code 字段：HTTP {response.status_code}，"
                    f"body={response.text[:500]}"
                )

            if payload.get("code") != 0:
                raise self._response_error(response, payload)

            if "data" not in payload:
                raise RuntimeError(
                    f"飞书 API 响应缺少 data 字段：code=0，"
                    f"body={response.text[:500]}"
                )

            data = payload["data"]
            if data is None:
                raise RuntimeError(
                    f"飞书 API 返回 data 为 null，无法继续："
                    f"HTTP {response.status_code}，body={response.text[:500]}"
                )
            return data

        raise RuntimeError(f"飞书 API 请求失败：{last_error}")


feishu = FeishuClient()
