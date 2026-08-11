import unittest

import httpx
from fastapi import FastAPI

from app.security import InternalServiceAuthMiddleware, SecurityHeadersMiddleware


TOKEN = "a-secure-test-token-with-32-characters"


class InternalServiceAuthMiddlewareTest(unittest.IsolatedAsyncioTestCase):
    def app(self, token=TOKEN):
        app = FastAPI()
        app.add_middleware(InternalServiceAuthMiddleware, token=token)

        @app.get("/health")
        async def health():
            return {"status": "UP"}

        @app.get("/internal/v1/probe")
        async def probe():
            return {"ok": True}

        return app

    async def get(self, app, path, headers=None):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path, headers=headers)

    async def test_internal_endpoint_requires_matching_token(self):
        self.assertEqual(401, (await self.get(self.app(), "/internal/v1/probe")).status_code)
        self.assertEqual(401, (await self.get(
            self.app(), "/internal/v1/probe",
            {"X-Internal-Service-Token": "wrong-token"})).status_code)
        response = await self.get(
            self.app(), "/internal/v1/probe",
            {"X-Internal-Service-Token": TOKEN})
        self.assertEqual(200, response.status_code)

    async def test_health_remains_public_and_empty_configuration_is_compatible(self):
        self.assertEqual(200, (await self.get(self.app(), "/health")).status_code)
        self.assertEqual(200, (await self.get(
            self.app(""), "/internal/v1/probe")).status_code)

    def test_configured_token_must_be_long_enough(self):
        with self.assertRaises(ValueError):
            InternalServiceAuthMiddleware(object(), token="too-short")

    async def test_security_headers_are_applied(self):
        app = self.app("")
        app.add_middleware(SecurityHeadersMiddleware)

        response = await self.get(app, "/health")

        self.assertEqual("nosniff", response.headers["X-Content-Type-Options"])
        self.assertEqual("DENY", response.headers["X-Frame-Options"])
        self.assertEqual("no-referrer", response.headers["Referrer-Policy"])


if __name__ == "__main__":
    unittest.main()
