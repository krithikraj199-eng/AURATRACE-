"""Day 5 Flask public website, static assets, and error-page automated tests."""

from __future__ import annotations

import unittest

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app


class Day5FrontendTests(unittest.TestCase):
    """Verify Day 5 public routes, templates, static assets, and security boundaries."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls) -> None:
        cleanup_isolated_test_app(cls.app)

    def test_01_public_routes_return_200(self) -> None:
        routes = [
            ("/", b"NATURE."),
            ("/about", b"Restoring Verifiable Provenance"),
            ("/how-it-works", b"How AURA TRACE Works"),
            ("/verify", b"Verify an Ayurvedic Product"),
            ("/login", b"Sign In to AURA TRACE"),
            ("/register", b"Stakeholder Registration"),
            ("/help", b"Help &amp; Frequently Asked Questions"),
            ("/status", b"System Connectivity Status"),
        ]
        for path, expected_bytes in routes:
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                self.assertIn(expected_bytes, resp.data)
                self.assertIn(b"auratrace.css", resp.data)
                self.assertIn(b"auratrace.js", resp.data)

    def test_02_static_assets_served_locally(self) -> None:
        assets = [
            "/static/css/auratrace.css",
            "/static/js/auratrace.js",
            "/static/images/logo-mark.svg",
            "/static/images/hero-capsule.jpg",
            "/static/images/hero-botanical.jpg",
            "/static/images/about-herbs.jpg",
            "/static/images/herb-ashwagandha.jpg",
            "/static/images/herb-tulsi.jpg",
            "/static/images/herb-neem.jpg",
            "/static/images/herb-turmeric.jpg",
            "/static/images/herb-amla.jpg",
            "/static/vendor/bootstrap/bootstrap.min.css",
            "/static/vendor/bootstrap/bootstrap.bundle.min.js",
            "/static/vendor/lucide/lucide.min.js",
        ]
        for asset in assets:
            with self.subTest(asset=asset):
                resp = self.client.get(asset)
                try:
                    self.assertEqual(resp.status_code, 200)
                    self.assertGreater(len(resp.data), 100)
                finally:
                    resp.close()

    def test_03_register_excludes_administrator_self_signup(self) -> None:
        resp = self.client.get("/register")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b'value="administrator"', resp.data)
        self.assertIn(b'value="farmer_collector"', resp.data)
        self.assertIn(b'value="manufacturer"', resp.data)

    def test_04_login_and_verify_pages_security_markers(self) -> None:
        login_resp = self.client.get("/login")
        self.assertIn(b"data-toggle-password", login_resp.data)
        self.assertIn(b'name="csrf_token"', login_resp.data)

        verify_resp = self.client.get("/verify")
        self.assertIn(b"Illustrative Example Only", verify_resp.data)
        self.assertIn(b"Day 20 Consumer Portal Live", verify_resp.data)

    def test_05_custom_404_error_page(self) -> None:
        resp = self.client.get("/this-route-does-not-exist-404")
        self.assertEqual(resp.status_code, 404)
        self.assertIn(b"Error 404", resp.data)
        self.assertIn(b"Page Not Found", resp.data)
        self.assertIn(b"auratrace.css", resp.data)

    def test_06_status_restricted_outside_dev_mode(self) -> None:
        prod_app = create_isolated_test_app(production_like=True)
        try:
            prod_client = prod_app.test_client()
            resp = prod_client.get("/status")
            self.assertEqual(resp.status_code, 403)
        finally:
            cleanup_isolated_test_app(prod_app)


if __name__ == "__main__":
    unittest.main(verbosity=2)
