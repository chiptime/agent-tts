"""PN-12 S1: the ``/pair`` limiter keys on the Tailscale identity the
access gate already trusts, and keeps today's direct-peer key for every
request without an accepted identity.

The key derivation is a pure function over the request's headers, the
configured trusted user and the direct peer address; the limiter
bookkeeping itself is untouched (10 attempts / 60 s per bucket, 429
shape, bounded memory). Every identity problem degrades to today's
behavior: availability never gets narrower, an untrusted identity never
gets wider.
"""

from __future__ import annotations

import herdr_brain.pairing as pairing


class _FakeClock:
    def __init__(self) -> None:
        self.t = 1_000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


# ── the key derivation ────────────────────────────────────────────────────────


def test_an_accepted_identity_keys_the_bucket_on_the_identity():
    headers = {"tailscale-user-login": "op@tailnet.ts.net"}
    assert (
        pairing.pair_limit_key(headers, "op@tailnet.ts.net", "127.0.0.1")
        == "tailscale:op@tailnet.ts.net"
    )


def test_two_different_identities_never_share_a_bucket():
    trusted = "op@tailnet.ts.net"
    trusted_key = pairing.pair_limit_key(
        {"tailscale-user-login": trusted}, trusted, "127.0.0.1"
    )
    other_key = pairing.pair_limit_key(
        {"tailscale-user-login": "intruder@tailnet.ts.net"}, trusted, "127.0.0.1"
    )
    assert trusted_key != other_key


def test_an_absent_header_keeps_the_direct_peer_key():
    assert pairing.pair_limit_key({}, "op@tailnet.ts.net", "10.1.2.3") == "10.1.2.3"


def test_an_untrusted_or_empty_login_never_takes_the_identity_bucket():
    trusted = "op@tailnet.ts.net"
    assert (
        pairing.pair_limit_key(
            {"tailscale-user-login": "intruder@tailnet.ts.net"}, trusted, "10.1.2.3"
        )
        == "10.1.2.3"
    )
    assert (
        pairing.pair_limit_key({"tailscale-user-login": ""}, trusted, "10.1.2.3")
        == "10.1.2.3"
    )


def test_no_trusted_user_configured_keeps_exactly_todays_peer_key():
    # The gate's identity rule does not even run, so no header value is
    # an accepted identity — present or not, the bucket is the peer's.
    assert (
        pairing.pair_limit_key({"tailscale-user-login": "op@tailnet.ts.net"}, "", "10.1.2.3")
        == "10.1.2.3"
    )
    assert pairing.pair_limit_key({}, "", "10.1.2.3") == "10.1.2.3"


# ── bucket independence over the unchanged limiter ────────────────────────────


def test_the_rate_constants_are_unchanged():
    assert pairing.PAIR_RATE_ATTEMPTS == 10
    assert pairing.PAIR_RATE_WINDOW_S == 60.0


def test_identity_and_peer_budgets_are_independent_buckets():
    clock = _FakeClock()
    limiter = pairing.ClaimRateLimiter(now=clock)
    trusted = "op@tailnet.ts.net"
    identity_key = pairing.pair_limit_key(
        {"tailscale-user-login": trusted}, trusted, "127.0.0.1"
    )
    peer_key = pairing.pair_limit_key({}, trusted, "10.1.2.3")
    assert identity_key != peer_key

    for _ in range(10):
        assert limiter.check(identity_key) is None
    assert limiter.check(identity_key) == 60  # the identity budget is spent
    # The peer's own bucket is untouched by the identity's exhaustion.
    assert limiter.check(peer_key) is None
    for _ in range(10):
        limiter.check(peer_key)
    assert limiter.check(peer_key) == 60
    # The window slides per bucket.
    clock.advance(61.0)
    assert limiter.check(identity_key) is None
