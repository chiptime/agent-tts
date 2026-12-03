"""Optional JWT identity gate; never logs or persists assertions.

Only direct ASGI peer addresses explicitly listed in
HERDR_BRAIN_IDENTITY_TRUSTED_PROXIES are trusted. Configure the proxy to
strip inbound assertion headers and inject its own; never trust forwarded
client address headers as evidence of the direct peer.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import math
import threading
import time
from dataclasses import dataclass
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

from .access import IDENTITY_NOT_TRUSTED, IDENTITY_REQUIRED

logger = logging.getLogger(__name__)


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def _number(value: str) -> int:
    return int.from_bytes(_decode(value), "big")


def _fetch(url: str) -> dict:
    # JWKS comes exclusively from operator configuration, never a JWT header.
    with urlopen(url, timeout=3) as response:
        # A redirect must not substitute a different trust root, even if the
        # original configured URL used HTTPS.
        if response.geturl() != url:
            raise ValueError("JWKS redirects are not trusted")
        data = response.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("JWKS too large")
    return json.loads(data)


@dataclass(frozen=True)
class IdentityResult:
    accepted: bool
    identity: str | None = None
    refusal: str | None = None


class IdentityGate:
    def __init__(self, cfg, fetch=None, clock=time.time, monotonic=time.monotonic):
        self.cfg = cfg
        self.fetch = fetch or _fetch
        self.clock = clock
        self.monotonic = monotonic
        self.lock = threading.Lock()
        self.keys = []
        self.expires = 0.0
        self.stale_until = 0.0
        self.retry_after = 0.0
        try:
            self.proxies = tuple(ipaddress.ip_network(x, strict=False) for x in cfg.identity_trusted_proxies)
        except ValueError:
            self.proxies = ()

    def _keys(self, kid):
        with self.lock:
            now = self.monotonic()
            matches = [key for key in self.keys if key.get("kid") == kid]
            if (now >= self.expires or not matches) and now >= self.retry_after:
                try:
                    result = self.fetch(self.cfg.identity_jwks_url)
                    keys = result["keys"]
                    if not isinstance(keys, list) or not all(isinstance(k, dict) for k in keys):
                        raise ValueError("invalid JWKS")
                    self.keys = keys
                    self.expires = now + self.cfg.identity_jwks_ttl_s
                    self.stale_until = self.expires + self.cfg.identity_jwks_ttl_s
                    self.retry_after = now + 30
                except Exception:  # noqa: BLE001 — no token or response in logs
                    self.retry_after = now + 30
                    logger.warning("identity gate JWKS refresh failed; using cached keys within stale limit")
            # Stale keys are only usable for one extra TTL; a prolonged outage
            # cannot authorize indefinitely with an issuer-revoked key.
            if now >= self.stale_until:
                return []
            return [key for key in self.keys if key.get("kid") == kid]

    def verify(self, headers, peer):
        rejected = IdentityResult(False, refusal=IDENTITY_NOT_TRUSTED)
        try:
            address = ipaddress.ip_address(peer)
            trusted = any(address in network for network in self.proxies)
        except (ValueError, TypeError):
            trusted = False
        if not trusted:
            return rejected
        raw = headers.get(self.cfg.identity_header.lower(), "")
        if not raw:
            return IdentityResult(True) if self.cfg.identity_optional else IdentityResult(False, refusal=IDENTITY_REQUIRED)
        try:
            if len(raw) > 16384 or not self.cfg.identity_audience:
                return rejected
            parts = raw.split(".")
            if len(parts) != 3:
                return rejected
            header = json.loads(_decode(parts[0]))
            claims = json.loads(_decode(parts[1]))
            if not isinstance(header, dict) or not isinstance(claims, dict):
                return rejected
            alg, kid = header.get("alg"), header.get("kid")
            if alg not in ("RS256", "ES256") or not isinstance(kid, str) or not kid or "crit" in header:
                return rejected
            keys = self._keys(kid)
            if len(keys) != 1:
                return rejected
            jwk = keys[0]
            if jwk.get("alg", alg) != alg or jwk.get("use", "sig") != "sig":
                return rejected
            signature = _decode(parts[2])
            message = (parts[0] + "." + parts[1]).encode("ascii")
            if alg == "RS256" and jwk.get("kty") == "RSA":
                public = rsa.RSAPublicNumbers(_number(jwk["e"]), _number(jwk["n"])).public_key()
                if public.key_size < 2048:
                    return rejected
                public.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
            elif alg == "ES256" and jwk.get("kty") == "EC" and jwk.get("crv") == "P-256" and len(signature) == 64:
                public = ec.EllipticCurvePublicNumbers(_number(jwk["x"]), _number(jwk["y"]), ec.SECP256R1()).public_key()
                signature = utils.encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big"))
                public.verify(signature, message, ec.ECDSA(hashes.SHA256()))
            else:
                return rejected
            now, leeway = self.clock(), self.cfg.identity_leeway_s
            exp, nbf = claims.get("exp"), claims.get("nbf")
            valid_number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
            if not valid_number(exp) or now >= exp + leeway:
                return rejected
            if nbf is not None and (not valid_number(nbf) or now + leeway < nbf):
                return rejected
            aud = claims.get("aud")
            if not (aud == self.cfg.identity_audience or isinstance(aud, list) and self.cfg.identity_audience in aud):
                return rejected
            if self.cfg.identity_issuer and claims.get("iss") != self.cfg.identity_issuer:
                return rejected
            identity = claims.get("email") or claims.get("sub")
            if not isinstance(identity, str):
                identity = None
            elif identity:
                # Claims can contain arbitrary opaque credentials, so pattern
                # masking cannot safely distinguish them from subject IDs.
                # A stable fingerprint attributes the actor without persisting
                # any attacker-controlled claim bytes.
                identity = "sha256:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
            return IdentityResult(True, identity=identity)
        except (ValueError, TypeError, KeyError, UnicodeError, InvalidSignature, OverflowError):
            return rejected
