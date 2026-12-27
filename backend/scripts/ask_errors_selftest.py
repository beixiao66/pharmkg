import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from openai import APIConnectionError, APITimeoutError, RateLimitError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ask_errors import ask_failure


class AskErrorTest(unittest.TestCase):
    def test_model_errors(self):
        request = httpx.Request('POST', 'https://example.invalid')
        response = httpx.Response(429, request=request)
        for error, status, message in [
            (APITimeoutError(request=request), 504, '超时'),
            (APIConnectionError(request=request), 502, '模型服务'),
            (RateLimitError('internal', response=response, body=None), 503, '繁忙'),
        ]:
            with self.subTest(status=status):
                caught = ask_failure(error)
                self.assertEqual(caught.status_code, status)
                self.assertIn(message, caught.detail)
        self.assertEqual(ask_failure(RuntimeError('secret configuration')).detail, '问答服务暂不可用，请联系管理员检查配置。')
        self.assertIsNone(ask_failure(ValueError('unexpected')))


if __name__ == '__main__':
    unittest.main()
