"""模型服务配置诊断测试。"""
import unittest
from unittest.mock import patch

from app.agents import llm as llm_module


class _FakeResponse:
    status_code = 503
    text = '{"status":"error","message":"Sorry, something went wrong when the server processing your request"}'

    def json(self):
        return {
            "status": "error",
            "message": "Sorry, something went wrong when the server processing your request",
        }


class _FakeClient:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, *_args, **_kwargs):
        return _FakeResponse()


class LlmDiagnosticsTest(unittest.TestCase):
    def test_diagnose_config_explains_http_503(self):
        with patch.object(llm_module.httpx, "Client", lambda **_kwargs: _FakeClient()):
            result = llm_module.LLMService().diagnose_config({
                "protocol": "openai-compatible",
                "api_key": "test-key",
                "base_url": "https://api.example.com/v1",
                "model": "test-model",
            })

        self.assertFalse(result["ok"])
        self.assertEqual(result["status_code"], 503)
        self.assertEqual(result["error_code"], "HTTP_503")
        self.assertIn("暂时不可用", result["error"])
        self.assertIn("稍后重试", result["error"])
        self.assertEqual(result["steps"][-1]["label"], "服务可用性")
        self.assertIn("服务商信息", result["steps"][-1]["message"])
        self.assertNotIn("{", result["steps"][-1]["message"])


if __name__ == "__main__":
    unittest.main()
