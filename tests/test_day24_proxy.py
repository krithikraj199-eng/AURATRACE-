"""Day 24.4.1: Secure Reverse Proxy, Peer Allowlist, Spoof Prevention & Rate Limit Tests."""

from __future__ import annotations

import os
import re
import unittest
import uuid

from app import create_app
from app.auth.rate_limit import login_rate_limiter
from app.config import Config, ProductionConfig, TestConfig
from app.models.users import create_user
from app.services.consumer_portal_service import public_verify_rate_limiter
from tests.test_day24_wsgi import _valid_prod_env
from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app


class Day24ReverseProxyTests(unittest.TestCase):
    """Verify IP/CIDR-allowlisted ProxyFix middleware, proxy-only enforcement, and spoof rejection."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.base_app = create_isolated_test_app()
        cls.ctx = cls.base_app.app_context()
        cls.ctx.push()
        cls.tag = uuid.uuid4().hex[:8]
        cls.farmer_email = f"proxy_farmer_{cls.tag}@example.test"
        create_user(
            "Proxy Test Farmer",
            cls.farmer_email,
            "farmer_collector",
            "ProxyPass!99",
            approval_status="approved",
            is_active=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ctx.pop()
        cleanup_isolated_test_app(cls.base_app)

    def setUp(self) -> None:
        login_rate_limiter.clear_all()
        public_verify_rate_limiter.clear_all()

    def _make_proxy_app(
        self,
        *,
        trust_proxy: bool = True,
        trusted_proxy_ips: str = "127.0.0.1,10.20.0.0/24",
        require_trusted_proxy: bool = False,
        x_for: int = 1,
        x_proto: int = 1,
        x_host: int = 0,
        x_port: int = 0,
        x_prefix: int = 0,
        allow_extra: bool = False,
    ):
        class _ProxyTestConfig(TestConfig):
            TRUST_PROXY_HEADERS = trust_proxy
            TRUSTED_PROXY_IPS_RAW = trusted_proxy_ips
            REQUIRE_TRUSTED_PROXY = require_trusted_proxy
            PROXY_FIX_X_FOR = x_for
            PROXY_FIX_X_PROTO = x_proto
            PROXY_FIX_X_HOST = x_host
            PROXY_FIX_X_PORT = x_port
            PROXY_FIX_X_PREFIX = x_prefix
            PROXY_ALLOW_HOST_PORT_PREFIX = allow_extra
            PUBLIC_BASE_URL = "https://trace.example.org"
            TRUSTED_HOSTS_RAW = "trace.example.org,127.0.0.1"

        return create_app(_ProxyTestConfig)

    def test_01_proxy_trust_disabled_by_default_and_invalid_configs_fail_closed(self) -> None:
        self.assertFalse(Config.TRUST_PROXY_HEADERS)
        self.assertFalse(ProductionConfig.TRUST_PROXY_HEADERS)
        self.assertFalse(ProductionConfig.REQUIRE_TRUSTED_PROXY)

        # Default app ignores X-Forwarded-For and X-Forwarded-Proto
        client = self.base_app.test_client()
        res = client.get(
            "/",
            environ_base={"REMOTE_ADDR": "198.51.100.12"},
            headers={"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(res.status_code, 200)
        # Spoofed X-Forwarded-For cannot grant local loopback access to /status
        st = client.get(
            "/status",
            environ_base={"REMOTE_ADDR": "198.51.100.12"},
            headers={"X-Forwarded-For": "127.0.0.1"},
        )
        self.assertEqual(st.status_code, 403)

        # Invalid proxy startup configurations must fail closed
        for kwargs in (
            {"trusted_proxy_ips": ""},
            {"trusted_proxy_ips": "*"},
            {"trusted_proxy_ips": "0.0.0.0/0"},
            {"trusted_proxy_ips": "::/0"},
            {"trusted_proxy_ips": "not-an-ip"},
            {"trust_proxy": False, "require_trusted_proxy": True},
            {"x_for": 0, "x_proto": 1},
            {"x_for": 6},
            {"x_host": 1, "allow_extra": False},
            {"x_port": 1, "allow_extra": False},
            {"x_prefix": 1, "allow_extra": False},
        ):
            with self.subTest(bad_cfg=kwargs):
                with self.assertRaises(RuntimeError):
                    self._make_proxy_app(**kwargs)

        # ProductionConfig.from_env respects opt-in proxy validation
        env = _valid_prod_env()
        env["TRUST_PROXY_HEADERS"] = "1"
        env["TRUSTED_PROXY_IPS"] = ""
        with self.assertRaises(RuntimeError):
            create_app(ProductionConfig.from_env(env))

    def test_02_trusted_proxy_resolves_client_ip_https_hsts_and_secure_cookies(self) -> None:
        env = _valid_prod_env()
        env.update(
            {
                "TRUST_PROXY_HEADERS": "1",
                "TRUSTED_PROXY_IPS": "127.0.0.1,10.20.0.0/24",
                "REQUIRE_TRUSTED_PROXY": "1",
            }
        )
        prod_app = create_app(ProductionConfig.from_env(env))
        client = prod_app.test_client()

        for proxy_peer in ("127.0.0.1", "10.20.0.15", "::ffff:127.0.0.1"):
            with self.subTest(peer=proxy_peer):
                r = client.get(
                    "/login",
                    environ_base={"REMOTE_ADDR": proxy_peer, "wsgi.url_scheme": "http"},
                    headers={
                        "Host": "trace.example.org",
                        "X-Forwarded-For": "203.0.113.45",
                        "X-Forwarded-Proto": "https",
                    },
                )
                self.assertEqual(r.status_code, 200)
                self.assertIn("max-age=31536000", r.headers.get("Strict-Transport-Security", ""))
                self.assertIn("Content-Security-Policy", r.headers)

        # Rate limiter must track distinct forwarded client IPs behind the SAME proxy separately
        proxy_app = self._make_proxy_app(require_trusted_proxy=True)
        proxy_app.config["SESSION_COOKIE_SECURE"] = True
        pclient = proxy_app.test_client()
        login_page = pclient.get(
            "/login",
            environ_base={"REMOTE_ADDR": "10.20.0.15"},
            headers={
                "Host": "trace.example.org",
                "X-Forwarded-For": "198.51.100.10",
                "X-Forwarded-Proto": "https",
            },
        )
        csrf_m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', login_page.get_data(as_text=True))
        self.assertIsNotNone(csrf_m)
        csrf_tok = csrf_m.group(1)

        for _ in range(5):
            resp = pclient.post(
                "/login",
                base_url="https://trace.example.org",
                environ_base={"REMOTE_ADDR": "10.20.0.15"},
                headers={
                    "Host": "trace.example.org",
                    "Referer": "https://trace.example.org/login",
                    "X-Forwarded-For": "198.51.100.10",
                    "X-Forwarded-Proto": "https",
                },
                data={"csrf_token": csrf_tok, "email": self.farmer_email, "password": "WrongPassword!99"},
            )
            self.assertEqual(resp.status_code, 401)

        # 6th attempt from attacker IP 198.51.100.10 is rate-limited
        blocked = pclient.post(
            "/login",
            base_url="https://trace.example.org",
            environ_base={"REMOTE_ADDR": "10.20.0.15"},
            headers={
                "Host": "trace.example.org",
                "Referer": "https://trace.example.org/login",
                "X-Forwarded-For": "198.51.100.10",
                "X-Forwarded-Proto": "https",
            },
            data={"csrf_token": csrf_tok, "email": self.farmer_email, "password": "WrongPassword!99"},
        )
        self.assertEqual(blocked.status_code, 429)

        # Different client IP 198.51.100.99 behind the same proxy still logs in & receives Secure cookie
        other_client = proxy_app.test_client()
        other_page = other_client.get(
            "/login",
            base_url="https://trace.example.org",
            environ_base={"REMOTE_ADDR": "10.20.0.15"},
            headers={
                "Host": "trace.example.org",
                "X-Forwarded-For": "198.51.100.99",
                "X-Forwarded-Proto": "https",
            },
        )
        other_csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', other_page.get_data(as_text=True)).group(1)
        other = other_client.post(
            "/login",
            base_url="https://trace.example.org",
            environ_base={"REMOTE_ADDR": "10.20.0.15"},
            headers={
                "Host": "trace.example.org",
                "Referer": "https://trace.example.org/login",
                "X-Forwarded-For": "198.51.100.99",
                "X-Forwarded-Proto": "https",
            },
            data={"csrf_token": other_csrf, "email": self.farmer_email, "password": "ProxyPass!99"},
        )
        self.assertEqual(other.status_code, 302)
        set_cookies = other.headers.getlist("Set-Cookie")
        self.assertTrue(any("HttpOnly" in c and "Secure" in c for c in set_cookies))

    def test_03_spoofed_headers_untrusted_peers_and_proxy_only_rejection(self) -> None:
        # 1. Mixed mode (require_trusted_proxy=False): untrusted peer's X-Forwarded-* is ignored
        mixed_app = self._make_proxy_app(require_trusted_proxy=False)
        mclient = mixed_app.test_client()
        spoof_status = mclient.get(
            "/status",
            environ_base={"REMOTE_ADDR": "198.51.100.77", "wsgi.url_scheme": "http"},
            headers={
                "Host": "trace.example.org",
                "X-Forwarded-For": "127.0.0.1",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(spoof_status.status_code, 403)

        # 2. Proxy-only mode (require_trusted_proxy=True): untrusted peer rejected directly with 403
        strict_app = self._make_proxy_app(require_trusted_proxy=True)
        sclient = strict_app.test_client()
        direct = sclient.get(
            "/",
            environ_base={"REMOTE_ADDR": "198.51.100.77"},
            headers={"Host": "trace.example.org", "X-Forwarded-For": "203.0.113.5", "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(direct.status_code, 403)
        self.assertIn("untrusted proxy peer", direct.get_data(as_text=True).lower())

        # 3. Trusted peer receiving multi-hop spoofed X-Forwarded-For ("10.9.9.9, 198.51.100.88") must use rightmost 198.51.100.88
        spoof_hop = sclient.get(
            "/status",
            environ_base={"REMOTE_ADDR": "10.20.0.15"},
            headers={
                "Host": "trace.example.org",
                "X-Forwarded-For": "127.0.0.1, 198.51.100.88",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(spoof_hop.status_code, 403)

        # 4. Malformed X-Forwarded-For or invalid X-Forwarded-Proto from peer rejected cleanly (400)
        bad_ip = sclient.get(
            "/",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"Host": "trace.example.org", "X-Forwarded-For": "not_an_ip", "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(bad_ip.status_code, 400)

        bad_proto = sclient.get(
            "/",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"Host": "trace.example.org", "X-Forwarded-For": "203.0.113.5", "X-Forwarded-Proto": "javascript"},
        )
        self.assertEqual(bad_proto.status_code, 400)

        # 5. X-Forwarded-Host and untrusted Host header remain rejected with 400 even behind trusted proxy
        bad_xf_host = sclient.get(
            "/",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={
                "Host": "trace.example.org",
                "X-Forwarded-For": "203.0.113.5",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "evil.attacker.invalid",
            },
        )
        self.assertEqual(bad_xf_host.status_code, 400)

        bad_host = sclient.get(
            "/",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"Host": "evil.attacker.invalid", "X-Forwarded-For": "203.0.113.5", "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(bad_host.status_code, 400)


if __name__ == "__main__":
    unittest.main()
