import time
import unittest
from unittest import mock

from feishu_client import FeishuClient
from server import _expect_dict, _normalize_document_id, _require_field


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None, text=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text if text is not None else str(payload)

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def make_client(times=3):
    client = FeishuClient(timeout=1, max_retries=times)
    client._token = "fake-token"
    client._token_expire_at = time.time() + 3600
    return client


class ExpectDictTests(unittest.TestCase):
    def test_accepts_dict(self):
        self.assertEqual(_expect_dict({"a": 1}), {"a": 1})

    def test_rejects_none_instead_of_silent_empty(self):
        with self.assertRaises(RuntimeError):
            _expect_dict(None, "文档元数据")

    def test_rejects_list_instead_of_silent_empty(self):
        with self.assertRaises(RuntimeError):
            _expect_dict([1, 2])

    def test_rejects_string(self):
        with self.assertRaises(RuntimeError):
            _expect_dict("ok")

    def test_require_field_raises_when_missing(self):
        with self.assertRaises(RuntimeError):
            _require_field({"title": "x"}, "document", "文档元数据")

    def test_require_field_returns_value(self):
        self.assertEqual(_require_field({"document": 1}, "document", "ctx"), 1)


class NormalizeDocumentIdTests(unittest.TestCase):
    def test_plain_obj_token(self):
        token, warning = _normalize_document_id("T5fEdSGZao35dxxptwqcvtyOn0H")
        self.assertEqual(token, "T5fEdSGZao35dxxptwqcvtyOn0H")
        self.assertEqual(warning, "")

    def test_extracts_from_docx_url(self):
        url = "https://xxx.feishu.cn/docx/T5fEdSGZao35dxxptwqcvtyOn0H?from=share"
        token, warning = _normalize_document_id(url)
        self.assertEqual(token, "T5fEdSGZao35dxxptwqcvtyOn0H")
        self.assertEqual(warning, "")

    def test_extracts_from_wiki_url_and_warns(self):
        url = "https://xxx.feishu.cn/wiki/wikcnAbCdEf123456"
        token, warning = _normalize_document_id(url)
        self.assertEqual(token, "wikcnAbCdEf123456")
        self.assertIn("obj_token", warning)

    def test_wiki_node_token_warns_but_not_blocked(self):
        token, warning = _normalize_document_id("wikcnAbCdEf123456")
        self.assertEqual(token, "wikcnAbCdEf123456")
        self.assertTrue(warning)

    def test_rejects_empty(self):
        with self.assertRaises(ValueError):
            _normalize_document_id("   ")


class RequestContractTests(unittest.TestCase):
    def test_returns_data_directly(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse({"code": 0, "data": {"items": [1]}})
        )
        self.assertEqual(client.request("GET", "/x"), {"items": [1]})

    def test_list_data_is_not_wrapped(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse({"code": 0, "data": [{"id": 1}]})
        )
        self.assertEqual(client.request("GET", "/x"), [{"id": 1}])

    def test_missing_code_raises(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse({"msg": "ok", "data": {}})
        )
        with self.assertRaises(RuntimeError) as ctx:
            client.request("GET", "/x")
        self.assertIn("缺少 code", str(ctx.exception))

    def test_missing_data_raises(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse({"code": 0, "msg": "ok"})
        )
        with self.assertRaises(RuntimeError) as ctx:
            client.request("GET", "/x")
        self.assertIn("缺少 data", str(ctx.exception))

    def test_null_data_raises(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse({"code": 0, "data": None})
        )
        with self.assertRaises(RuntimeError) as ctx:
            client.request("GET", "/x")
        self.assertIn("null", str(ctx.exception))

    def test_api_error_surfaces_code_and_request_id(self):
        client = make_client()
        client.session.request = mock.Mock(
            return_value=FakeResponse(
                {"code": 99992402, "msg": "field validation failed"},
                status_code=400,
                headers={"x-tt-logid": "REQ-123"},
            )
        )
        with self.assertRaises(RuntimeError) as ctx:
            client.request("GET", "/x")
        message = str(ctx.exception)
        self.assertIn("99992402", message)
        self.assertIn("REQ-123", message)

    def test_token_refresh_retries_without_consuming_retry_quota(self):
        client = make_client(times=1)
        client.get_tenant_access_token = mock.Mock(side_effect=["token-1", "token-2"])
        client.session.request = mock.Mock(
            side_effect=[
                FakeResponse({"code": 99991663, "msg": "token invalid"}, status_code=400),
                FakeResponse({"code": 0, "data": {"ok": True}}),
            ]
        )
        self.assertEqual(client.request("GET", "/x"), {"ok": True})
        self.assertEqual(client.session.request.call_count, 2)
        self.assertEqual(client.get_tenant_access_token.call_count, 2)


if __name__ == "__main__":
    unittest.main()
