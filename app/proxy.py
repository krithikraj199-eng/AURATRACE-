"""Fail-closed reverse-proxy IP/CIDR allowlist validation and conditional Werkzeug ProxyFix wrapper."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import ipaddress
import json
from typing import Any

from werkzeug.http import parse_list_header
from werkzeug.middleware.proxy_fix import ProxyFix

_ALLOWED_PROTO_SCHEMES = frozenset({"http", "https"})
_MAX_PROXY_HOPS = 5


def _cfg_get(config_source: Any, key: str, default: Any = None) -> Any:
    if isinstance(config_source, Mapping):
        return config_source.get(key, default)
    return getattr(config_source, key, default)


def _parse_hop_int(raw_val: Any, default: int = 0) -> int | None:
    if isinstance(raw_val, bool):
        return None
    try:
        return int(str(default if raw_val is None or raw_val == "" else raw_val).strip())
    except (TypeError, ValueError):
        return None


def _normalize_ip(raw_ip: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = (raw_ip or "").strip()
    if cleaned.startswith("[") and "]" in cleaned:
        cleaned = cleaned[1:cleaned.index("]")]
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    if not cleaned:
        return None
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def parse_trusted_proxy_networks(
    config_source: Any,
) -> tuple[list[ipaddress.IPv4Network | ipaddress.IPv6Network], list[str]]:
    """Parse and strictly validate configured trusted proxy IP/CIDR ranges."""
    tokens: list[str] = []
    raw_str = str(_cfg_get(config_source, "TRUSTED_PROXY_IPS_RAW", "") or "").strip()
    if raw_str:
        tokens.extend(part.strip() for part in raw_str.split(",") if part.strip())

    extra = _cfg_get(config_source, "TRUSTED_PROXY_IPS", None)
    if isinstance(extra, str):
        tokens.extend(part.strip() for part in extra.split(",") if part.strip())
    elif isinstance(extra, Iterable):
        tokens.extend(str(item).strip() for item in extra if str(item).strip())

    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    errors: list[str] = []

    for token in tokens:
        if token == "*":
            errors.append("TRUSTED_PROXY_IPS must not contain wildcard '*'.")
            continue
        try:
            net = ipaddress.ip_network(token, strict=False)
        except ValueError:
            errors.append(f"Invalid TRUSTED_PROXY_IPS entry: {token!r}.")
            continue
        if net.prefixlen == 0:
            errors.append(f"Refusing catch-all network range {token!r} in TRUSTED_PROXY_IPS.")
            continue
        networks.append(net)

    return networks, errors


def validate_proxy_configuration(
    config_source: Any,
) -> tuple[list[ipaddress.IPv4Network | ipaddress.IPv6Network], dict[str, Any]]:
    """Validate reverse-proxy configuration fail-closed and return parsed networks + normalized options."""
    trust_proxy = bool(_cfg_get(config_source, "TRUST_PROXY_HEADERS", False))
    require_proxy = bool(_cfg_get(config_source, "REQUIRE_TRUSTED_PROXY", False))

    errors: list[str] = []
    if require_proxy and not trust_proxy:
        errors.append("REQUIRE_TRUSTED_PROXY=1 requires TRUST_PROXY_HEADERS=1 and explicit TRUSTED_PROXY_IPS.")

    networks, net_errors = parse_trusted_proxy_networks(config_source)
    errors.extend(net_errors)

    x_for = _parse_hop_int(_cfg_get(config_source, "PROXY_FIX_X_FOR", 1), 1)
    x_proto = _parse_hop_int(_cfg_get(config_source, "PROXY_FIX_X_PROTO", 1), 1)
    x_host = _parse_hop_int(_cfg_get(config_source, "PROXY_FIX_X_HOST", 0), 0)
    x_port = _parse_hop_int(_cfg_get(config_source, "PROXY_FIX_X_PORT", 0), 0)
    x_prefix = _parse_hop_int(_cfg_get(config_source, "PROXY_FIX_X_PREFIX", 0), 0)
    allow_extra = bool(_cfg_get(config_source, "PROXY_ALLOW_HOST_PORT_PREFIX", False))

    for name, val in (
        ("PROXY_FIX_X_FOR", x_for),
        ("PROXY_FIX_X_PROTO", x_proto),
        ("PROXY_FIX_X_HOST", x_host),
        ("PROXY_FIX_X_PORT", x_port),
        ("PROXY_FIX_X_PREFIX", x_prefix),
    ):
        if val is None or val < 0 or val > _MAX_PROXY_HOPS:
            errors.append(f"{name} must be an integer between 0 and {_MAX_PROXY_HOPS}.")

    if trust_proxy:
        if not networks:
            errors.append("TRUSTED_PROXY_IPS must explicitly configure at least one IP or CIDR when TRUST_PROXY_HEADERS=1.")
        if x_for is not None and x_for < 1:
            errors.append("PROXY_FIX_X_FOR must be >= 1 when TRUST_PROXY_HEADERS=1.")
        if ((x_host or 0) > 0 or (x_port or 0) > 0 or (x_prefix or 0) > 0) and not allow_extra:
            errors.append(
                "Forwarded host, port, and prefix trust remain disabled unless PROXY_ALLOW_HOST_PORT_PREFIX=1 is explicitly set."
            )

    if errors:
        raise RuntimeError("Invalid reverse-proxy configuration: " + " | ".join(errors))

    return networks, {
        "trust_proxy": trust_proxy,
        "require_trusted_proxy": require_proxy,
        "x_for": int(x_for or 0),
        "x_proto": int(x_proto or 0),
        "x_host": int(x_host or 0),
        "x_port": int(x_port or 0),
        "x_prefix": int(x_prefix or 0),
    }


def _simple_wsgi_error(environ: dict[str, Any], start_response, status: str, message: str):
    accept = str(environ.get("HTTP_ACCEPT") or "")
    wants_json = ("application/json" in accept and "text/html" not in accept) or (
        str(environ.get("CONTENT_TYPE") or "").lower().startswith("application/json")
    )
    if wants_json:
        body = json.dumps({"ok": False, "error": message}).encode("utf-8")
        ctype = "application/json; charset=utf-8"
    else:
        body = f"<!doctype html><html><body><h1>{status}</h1><p>{message}</p></body></html>".encode("utf-8")
        ctype = "text/html; charset=utf-8"
    start_response(
        status,
        [
            ("Content-Type", ctype),
            ("Content-Length", str(len(body))),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "no-store"),
        ],
    )
    return [body]


class TrustedProxyMiddleware:
    """Validate immediate TCP peer IP before applying Werkzeug ProxyFix to forwarded headers."""

    def __init__(
        self,
        wsgi_app,
        *,
        trusted_networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
        x_for: int = 1,
        x_proto: int = 1,
        x_host: int = 0,
        x_port: int = 0,
        x_prefix: int = 0,
        require_trusted_proxy: bool = False,
    ) -> None:
        self.raw_app = wsgi_app
        self.trusted_networks = tuple(trusted_networks)
        self.x_for = x_for
        self.x_proto = x_proto
        self.require_trusted_proxy = require_trusted_proxy
        self.proxy_fix_app = ProxyFix(
            wsgi_app,
            x_for=x_for,
            x_proto=x_proto,
            x_host=x_host,
            x_port=x_port,
            x_prefix=x_prefix,
        )

    def _peer_is_trusted(self, raw_peer: str) -> bool:
        peer_ip = _normalize_ip(raw_peer)
        if peer_ip is None:
            return False
        return any(peer_ip in net for net in self.trusted_networks)

    def __call__(self, environ: dict[str, Any], start_response):
        raw_peer = str(environ.get("REMOTE_ADDR") or "").strip()
        is_trusted = self._peer_is_trusted(raw_peer)
        environ["aura.orig_remote_addr"] = raw_peer
        environ["aura.trusted_proxy_peer"] = is_trusted

        if not is_trusted:
            if self.require_trusted_proxy:
                return _simple_wsgi_error(
                    environ,
                    start_response,
                    "403 Forbidden",
                    "Direct origin request rejected: untrusted proxy peer.",
                )
            # Untrusted direct request: bypass ProxyFix so forwarded IP/scheme headers are never trusted
            return self.raw_app(environ, start_response)

        # Validate selected rightmost X-Forwarded-For / X-Forwarded-Proto entries from trusted peer
        raw_xff = environ.get("HTTP_X_FORWARDED_FOR")
        if raw_xff is not None and self.x_for > 0:
            xff_values = parse_list_header(str(raw_xff))
            if not xff_values or len(xff_values) < self.x_for:
                return _simple_wsgi_error(
                    environ,
                    start_response,
                    "400 Bad Request",
                    "Malformed X-Forwarded-For header.",
                )
            candidate_ip = _normalize_ip(xff_values[-self.x_for])
            if candidate_ip is None:
                return _simple_wsgi_error(
                    environ,
                    start_response,
                    "400 Bad Request",
                    "Invalid client IP in X-Forwarded-For header.",
                )

        raw_proto = environ.get("HTTP_X_FORWARDED_PROTO")
        if raw_proto is not None and self.x_proto > 0:
            proto_values = [v.strip().lower() for v in parse_list_header(str(raw_proto)) if v.strip()]
            if not proto_values or len(proto_values) < self.x_proto:
                return _simple_wsgi_error(
                    environ,
                    start_response,
                    "400 Bad Request",
                    "Malformed X-Forwarded-Proto header.",
                )
            selected_proto = proto_values[-self.x_proto]
            if selected_proto not in _ALLOWED_PROTO_SCHEMES:
                return _simple_wsgi_error(
                    environ,
                    start_response,
                    "400 Bad Request",
                    "Invalid scheme in X-Forwarded-Proto header.",
                )
            proto_values[-self.x_proto] = selected_proto
            environ["HTTP_X_FORWARDED_PROTO"] = ", ".join(proto_values)

        return self.proxy_fix_app(environ, start_response)


def configure_proxy_middleware(app) -> None:
    """Validate proxy configuration and conditionally attach TrustedProxyMiddleware to app.wsgi_app."""
    networks, opts = validate_proxy_configuration(app.config)
    app.config["TRUSTED_PROXY_NETWORKS"] = networks
    if not opts["trust_proxy"]:
        return

    app.wsgi_app = TrustedProxyMiddleware(
        app.wsgi_app,
        trusted_networks=networks,
        x_for=opts["x_for"],
        x_proto=opts["x_proto"],
        x_host=opts["x_host"],
        x_port=opts["x_port"],
        x_prefix=opts["x_prefix"],
        require_trusted_proxy=opts["require_trusted_proxy"],
    )
