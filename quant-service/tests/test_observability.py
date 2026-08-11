import json
import logging
import unittest

import httpx
from fastapi import FastAPI

from app.observability import RequestTracingMiddleware


class RequestTracingMiddlewareTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger = logging.getLogger(f"test.request.{id(self)}")
        self.app = FastAPI()
        self.app.add_middleware(RequestTracingMiddleware, logger=self.logger)

        @self.app.get("/probe")
        async def probe():
            return {"ok": True}

    async def request(self, headers=None):
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/probe?token=must-not-be-logged", headers=headers)

    async def test_valid_request_and_task_ids_are_returned_and_logged(self):
        with self.assertLogs(self.logger, level="INFO") as captured:
            response = await self.request({"X-Request-ID": "req-123",
                                           "X-Task-ID": "task-456"})

        payload = json.loads(captured.records[0].getMessage())
        self.assertEqual("req-123", response.headers["X-Request-ID"])
        self.assertEqual("task-456", response.headers["X-Task-ID"])
        self.assertEqual("req-123", payload["requestId"])
        self.assertEqual("/probe", payload["path"])
        self.assertNotIn("must-not-be-logged", captured.records[0].getMessage())

    async def test_invalid_external_id_is_replaced(self):
        response = await self.request({"X-Request-ID": "invalid id with spaces"})

        self.assertNotEqual("invalid id with spaces", response.headers["X-Request-ID"])
        self.assertNotIn("X-Task-ID", response.headers)


if __name__ == "__main__":
    unittest.main()
