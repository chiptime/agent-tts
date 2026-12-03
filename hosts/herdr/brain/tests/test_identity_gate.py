"""Security regression tests for the optional identity gate."""

import base64
import hashlib
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

from herdr_brain.config import load_settings
from herdr_brain.identity_gate import IdentityGate


def test_identity_gate_requires_jwks_and_audience():
    with pytest.raises(ValueError):
        load_settings({"HERDR_BRAIN_IDENTITY_HEADER": "cf-access-jwt-assertion"})
    with pytest.raises(ValueError):
        load_settings({
            "HERDR_BRAIN_IDENTITY_HEADER": "cf-access-jwt-assertion",
            "HERDR_BRAIN_IDENTITY_JWKS_URL": "https://identity.example/keys",
        })


def test_identity_gate_disabled_by_default():
    assert not load_settings({}).identity_header


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_jwks_redirect_to_http_is_rejected(monkeypatch):
    from herdr_brain import identity_gate

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "http://identity.example/keys"

        def read(self, _size):
            return b'{"keys":[]}'

    monkeypatch.setattr(identity_gate, "urlopen", lambda *_args, **_kwargs: Response())
    with pytest.raises(ValueError):
        identity_gate._fetch("https://identity.example/keys")


def test_signed_token_and_fail_closed_claims():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    integer = lambda n: b64(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    jwks = {"keys": [{"kty": "RSA", "kid": "one", "n": integer(numbers.n),
                      "e": integer(numbers.e)}]}
    settings = load_settings({
        "HERDR_BRAIN_IDENTITY_HEADER": "cf-access-jwt-assertion",
        "HERDR_BRAIN_IDENTITY_JWKS_URL": "https://identity.example/keys",
        "HERDR_BRAIN_IDENTITY_AUDIENCE": "brain",
        "HERDR_BRAIN_IDENTITY_TRUSTED_PROXIES": "127.0.0.1/32",
        "HERDR_BRAIN_IDENTITY_ISSUER": "https://issuer.example",
    })
    gate = IdentityGate(settings, fetch=lambda _: jwks)

    def token(claims, alg="RS256"):
        header = b64(json.dumps({"alg": alg, "kid": "one"}).encode())
        body = b64(json.dumps(claims).encode())
        signed = f"{header}.{body}".encode()
        signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{body}.{b64(signature)}"

    claims = {"sub": "alice", "aud": "brain", "iss": "https://issuer.example",
              "exp": time.time() + 300}
    def check(value, peer="127.0.0.1"):
        return gate.verify({"cf-access-jwt-assertion": value}, peer)

    assert check(token(claims)).identity == "sha256:" + hashlib.sha256(b"alice").hexdigest()
    assert not check(token(claims), "192.0.2.1").accepted
    assert not check(token({**claims, "aud": "other"})).accepted
    assert not check(token({k: v for k, v in claims.items() if k != "aud"})).accepted
    assert not check(token({k: v for k, v in claims.items() if k != "exp"})).accepted
    assert not check(token({**claims, "iss": "https://bad.example"})).accepted
    assert not check(token({**claims, "nbf": time.time() + 300})).accepted
    assert not check(token({**claims, "exp": time.time() - 300})).accepted
    assert not check(token(claims, "HS256")).accepted
    assert not check(token(claims, "none")).accepted
    sensitive_identity = check(token({**claims, "sub": "Bearer sk-secret-123456789"}))
    assert sensitive_identity.accepted
    assert sensitive_identity.identity != "Bearer sk-secret-123456789"
    from herdr_brain.pairing import generate_token
    opaque = generate_token(lambda n: bytes(range(n)))
    assert check(token({**claims, "sub": opaque})).identity != opaque


def test_missing_header_escape_does_not_accept_invalid_token():
    settings = load_settings({
        "HERDR_BRAIN_IDENTITY_HEADER": "assertion",
        "HERDR_BRAIN_IDENTITY_JWKS_URL": "https://identity.example/keys",
        "HERDR_BRAIN_IDENTITY_AUDIENCE": "brain",
        "HERDR_BRAIN_IDENTITY_TRUSTED_PROXIES": "127.0.0.1/32",
        "HERDR_BRAIN_IDENTITY_OPTIONAL": "1",
    })
    gate = IdentityGate(settings, fetch=lambda _: {})
    assert gate.verify({}, "127.0.0.1").accepted
    assert not gate.verify({}, "192.0.2.1").accepted
    assert not gate.verify({"assertion": "invalid"}, "127.0.0.1").accepted


def test_es256_and_jwks_outage_fail_closed():
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_numbers()
    settings = load_settings({
        "HERDR_BRAIN_IDENTITY_HEADER": "cf-access-jwt-assertion",
        "HERDR_BRAIN_IDENTITY_JWKS_URL": "https://identity.example/keys",
        "HERDR_BRAIN_IDENTITY_AUDIENCE": "brain",
        "HERDR_BRAIN_IDENTITY_TRUSTED_PROXIES": "127.0.0.1/32",
    })
    jwks = {"keys": [{"kty": "EC", "kid": "one", "crv": "P-256",
                      "x": b64(public.x.to_bytes(32, "big")),
                      "y": b64(public.y.to_bytes(32, "big"))}]}
    header = b64(json.dumps({"alg": "ES256", "kid": "one"}).encode())
    body = b64(json.dumps({"sub": "alice", "aud": ["brain"], "exp": time.time() + 300}).encode())
    signed = f"{header}.{body}".encode()
    r, s = utils.decode_dss_signature(key.sign(signed, ec.ECDSA(hashes.SHA256())))
    assertion = f"{header}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    headers = {"cf-access-jwt-assertion": assertion}
    assert IdentityGate(settings, fetch=lambda _: jwks).verify(headers, "127.0.0.1").accepted

    def offline(_):
        raise OSError("offline")

    assert not IdentityGate(settings, fetch=offline).verify(headers, "127.0.0.1").accepted


def test_middleware_audits_verified_identity_without_assertion(tmp_path, monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from herdr_brain.audit import AuditLog
    from herdr_brain.identity_gate import IdentityResult
    from herdr_brain.server import AccessMiddleware

    settings = load_settings({})
    from dataclasses import replace
    settings = replace(settings, allow_any_host=True, identity_header="assertion")
    audit = AuditLog(tmp_path / "audit.log")
    app = FastAPI()
    app.add_middleware(AccessMiddleware, cfg=settings, pairing=None)

    @app.get("/test")
    def endpoint(request: Request):
        audit.record({"action": "test"})
        return {"identity": request.state.identity}

    monkeypatch.setattr(IdentityGate, "verify", lambda self, headers, peer: IdentityResult(True, "alice"))
    with TestClient(app) as client:
        response = client.get("/test", headers={"assertion": "SECRET_ASSERTION"})
    assert response.json() == {"identity": "alice"}
    text = (tmp_path / "audit.log").read_text()
    assert json.loads(text)["identity"] == "alice"
    assert "SECRET_ASSERTION" not in text
