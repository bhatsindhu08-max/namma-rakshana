"""Tests for the API health endpoint."""

import unittest

from app.api.routes import health_check, router


class HealthEndpointTests(unittest.TestCase):
    def test_health_response(self):
        self.assertEqual(health_check(), {"status": "ok"})

    def test_health_route_is_registered(self):
        health_routes = [
            route
            for route in router.routes
            if getattr(route, "path", None) == "/health"
        ]

        self.assertEqual(len(health_routes), 1)
        self.assertIn("GET", health_routes[0].methods)


if __name__ == "__main__":
    unittest.main()