"""``GET /push/subscriptions`` (P132-62a): the device-gated, secret-free read.

The backend always knew which phones it may wake (``SubscriptionStore``)
and exposed nothing over HTTP. This route lists the active subscriptions
as a SAFE PROJECTION ONLY — the endpoint's hostname, the paired device
label, age and last delivery state — never the endpoint path/token, the
delivery keys or any bearer. These pins hold the SERVER contract: the
read is device-gated (403 unpaired once pairing is enforced, never
exempt), the projection is an allowlist by construction, and a corrupt
store is a loud 500 — never a false "no subscriptions".
"""

from __future__ import annotations

import pytest

import herdr_brain.server as server_module
from herdr_brain.webpush import StoreError, WebPushService
from herdr_brain.webpush.vapid import VapidError
from tests.test_push_routes import (
    FakeTransport,
    _valid_subscription_keys,
    make_client,
    make_push_service,
    pair_device,
    read_audit,
)

NOT_PAIRED = "dispositivo no emparejado"
REVOKED = "dispositivo revocado"
CORRUPT_DETAIL = "El almacén de suscripciones push está dañado."

#: Every key a projected row may carry — the allowlist IS the contract.
ROW_KEYS = {
    "id",
    "endpoint_host",
    "device",
    "created_at",
    "last_status",
    "last_at",
    "failures",
}
#: Key names a secret could hide behind, as a key or inside one.
FORBIDDEN_KEY_FRAGMENTS = (
    "endpoint",
    "keys",
    "p256dh",
    "auth",
    "token",
    "bearer",
    "user_agent",
)

# Distinctive secret bytes per subscription: the endpoint path/token,
# the two delivery keys and the device bearer must never survive the
# projection. Readable on purpose — a leaked fragment stands out in a
# failure message.
PATH_TOKEN_1 = "/fcm/send/TOKEN-alpha-0e1f2a3b4c5d"
PATH_TOKEN_2 = "/wpush/v2/TOKEN-beta-9f8e7d6c5b4a"
ENDPOINT_1 = "https://fcm.googleapis.com" + PATH_TOKEN_1
ENDPOINT_2 = "https://updates.push.services.mozilla.com" + PATH_TOKEN_2
# Userinfo and a port must collapse to the bare hostname too.
USERINFO_SECRET = "userinfo-passw0rd-secret"
ENDPOINT_3 = (
    f"https://operator:{USERINFO_SECRET}@push.example.invalid:8443/f/third-TOKEN-gamma"
)


@pytest.fixture
def state_dir(tmp_path):
    return tmp_path / "state"


@pytest.fixture
def transport():
    """A recording push transport (never a network)."""
    return FakeTransport()


def _bearer(token) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _subscribe(client, token, endpoint, keys):
    resp = client.post(
        "/push/subscribe",
        json={"endpoint": endpoint, "keys": keys},
        headers=_bearer(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _list(client, token=None):
    return client.get("/push/subscriptions", headers=_bearer(token) if token else {})


# -- S1: a paired device lists its subscriptions ----------------------------


def test_paired_device_lists_subscriptions_with_host_device_and_status(
    state_dir, transport
):
    push = make_push_service(state_dir, transport)
    client = make_client(state_dir, push_service=push)
    phone = pair_device(client, state_dir, label="phone")
    tablet = pair_device(client, state_dir, label="tablet")

    _subscribe(client, phone, ENDPOINT_1, _valid_subscription_keys())
    _subscribe(client, tablet, ENDPOINT_2, _valid_subscription_keys())

    resp = _list(client, phone)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"subscriptions"}
    rows = body["subscriptions"]
    assert len(rows) == 2

    # Oldest first, like SubscriptionStore.list().
    assert [row["endpoint_host"] for row in rows] == [
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
    ]
    assert [row["device"] for row in rows] == ["phone", "tablet"]
    for row in rows:
        assert set(row) == ROW_KEYS
        assert isinstance(row["id"], str) and len(row["id"]) == 16
        assert isinstance(row["created_at"], float) and row["created_at"] > 0
        assert row["last_status"] == "unconfirmed"  # subscribed, never sent to
        assert row["last_at"] == 0.0
        assert row["failures"] == 0

    # Two different endpoints never share an id; the id is not the endpoint.
    assert rows[0]["id"] != rows[1]["id"]
    for row in rows:
        assert "http" not in row["id"] and "/" not in row["id"]


def test_last_status_reflects_the_stored_delivery_state(state_dir):
    transport = FakeTransport(status=201)
    push = make_push_service(state_dir, transport)
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")
    _subscribe(client, token, ENDPOINT_1, _valid_subscription_keys())

    # Never sent to: nothing is known about this endpoint yet.
    row = _list(client, token).json()["subscriptions"][0]
    assert row["last_status"] == "unconfirmed"

    # One delivered round trip: ok, with the delivery time on record.
    assert client.post("/push/test", headers=_bearer(token)).json() == {"sent": 1}
    row = _list(client, token).json()["subscriptions"][0]
    assert row["last_status"] == "ok"
    assert row["last_at"] > 0
    assert row["failures"] == 0

    # The push service answers 5xx: the row is failing, not gone.
    transport.status = 503
    client.post("/push/test", headers=_bearer(token))
    row = _list(client, token).json()["subscriptions"][0]
    assert row["last_status"] == "failing"
    assert row["failures"] == 1
    assert row["last_at"] > 0  # the last success stays on record


def test_revoked_device_rows_leave_the_list(state_dir, transport):
    push = make_push_service(state_dir, transport)
    client = make_client(state_dir, push_service=push)
    phone = pair_device(client, state_dir, label="phone")
    tablet = pair_device(client, state_dir, label="tablet")
    _subscribe(client, phone, ENDPOINT_1, _valid_subscription_keys())
    _subscribe(client, tablet, ENDPOINT_2, _valid_subscription_keys())
    assert len(_list(client, phone).json()["subscriptions"]) == 2

    resp = client.post(
        "/devices/revoke", json={"label": "tablet"}, headers=_bearer(phone)
    )
    assert resp.status_code == 200, resp.text

    rows = _list(client, phone).json()["subscriptions"]
    assert [row["device"] for row in rows] == ["phone"]
    # The revoked credential itself cannot read the list any more.
    refused = _list(client, tablet)
    assert refused.status_code == 403
    assert refused.json()["detail"] == REVOKED


def test_no_subscriptions_is_an_empty_list_not_an_error(state_dir):
    client = make_client(state_dir, push_service=make_push_service(state_dir))
    resp = _list(client)
    assert resp.status_code == 200
    assert resp.json() == {"subscriptions": []}


def test_ids_are_stable_across_reads_and_a_service_reload(state_dir):
    transport = FakeTransport()
    push = make_push_service(state_dir, transport)
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")
    _subscribe(client, token, ENDPOINT_1, _valid_subscription_keys())
    first = _list(client, token).json()["subscriptions"][0]["id"]
    assert _list(client, token).json()["subscriptions"][0]["id"] == first

    # A fresh service reading the same file derives the same id.
    reloaded = make_client(state_dir, push_service=WebPushService(state_dir))
    assert [row["id"] for row in _list(reloaded, token).json()["subscriptions"]] == [
        first
    ]


# -- S2: device-gated read, never exempt ------------------------------------


def test_unpaired_device_is_refused_once_pairing_is_enforced(state_dir):
    push = make_push_service(state_dir)
    client = make_client(state_dir, push_service=push)

    # Before any device exists, enforcement is off (S11): reads are open.
    assert _list(client).status_code == 200

    token = pair_device(client, state_dir, label="phone")
    _subscribe(client, token, ENDPOINT_1, _valid_subscription_keys())

    refused = _list(client)
    assert refused.status_code == 403
    assert refused.json()["detail"] == NOT_PAIRED
    # The refusal body carries no subscription data.
    assert "subscriptions" not in refused.json()

    # The paired bearer opens the read.
    assert _list(client, token).status_code == 200


def test_query_string_device_token_is_not_accepted_on_this_route(state_dir):
    push = make_push_service(state_dir)
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")

    # Only /events and /audio/* may carry the credential in the query.
    resp = client.get("/push/subscriptions", params={"device_token": token})
    assert resp.status_code == 403
    assert resp.json()["detail"] == NOT_PAIRED
    # The same bearer in the header is what opens the (existing) route.
    assert _list(client, token).status_code == 200


# -- S3: zero secrets by construction ---------------------------------------


def test_serialization_carries_no_endpoint_path_keys_or_bearer(state_dir):
    push = make_push_service(state_dir)
    client = make_client(state_dir, push_service=push)
    phone = pair_device(client, state_dir, label="phone")
    keys_1 = _valid_subscription_keys()
    keys_2 = _valid_subscription_keys()
    _subscribe(client, phone, ENDPOINT_1, keys_1)
    _subscribe(client, phone, ENDPOINT_2, keys_2)
    _subscribe(client, phone, ENDPOINT_3, _valid_subscription_keys())

    resp = _list(client, phone)
    assert resp.status_code == 200
    text = resp.text

    secrets = {
        "endpoint path/token 1": PATH_TOKEN_1,
        "endpoint token 1": "TOKEN-alpha-0e1f2a3b4c5d",
        "endpoint path/token 2": PATH_TOKEN_2,
        "endpoint token 2": "TOKEN-beta-9f8e7d6c5b4a",
        "endpoint 3 token": "third-TOKEN-gamma",
        "userinfo user": "operator:",
        "userinfo password": USERINFO_SECRET,
        "p256dh 1": keys_1["p256dh"],
        "auth 1": keys_1["auth"],
        "p256dh 2": keys_2["p256dh"],
        "auth 2": keys_2["auth"],
        "device bearer": phone,
        "scheme": "://",
    }
    for name, secret in secrets.items():
        assert secret not in text, f"{name} leaked into the response"

    rows = resp.json()["subscriptions"]
    assert len(rows) == 3
    for row in rows:
        # The exact allowlist: no key a secret could hide behind exists.
        assert set(row) == ROW_KEYS
        for forbidden in FORBIDDEN_KEY_FRAGMENTS:
            assert forbidden not in row

    # The hostname is the parsed host only: no userinfo, no port, no path.
    assert [row["endpoint_host"] for row in rows] == [
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "push.example.invalid",
    ]
    # The id is a one-way fingerprint: it shares no run of the endpoint.
    for row, endpoint in zip(rows, (ENDPOINT_1, ENDPOINT_2, ENDPOINT_3)):
        assert row["id"] not in endpoint
        assert endpoint not in row["id"]


def test_reading_the_list_writes_nothing(state_dir):
    push = make_push_service(state_dir)
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")
    _subscribe(client, token, ENDPOINT_1, _valid_subscription_keys())
    store_file = state_dir / "push-subscriptions.json"
    before = store_file.read_bytes()
    audit_before = read_audit(state_dir)

    assert _list(client, token).status_code == 200
    assert _list(client).status_code == 403

    assert store_file.read_bytes() == before
    assert read_audit(state_dir) == audit_before


# -- fail closed -------------------------------------------------------------


def test_corrupt_store_is_a_loud_500_and_bytes_stay_identical(state_dir):
    state_dir.mkdir(parents=True, exist_ok=True)
    corrupt = b"{ this is not the subscriptions file"
    (state_dir / "push-subscriptions.json").write_bytes(corrupt)
    push = WebPushService(state_dir)  # loads the corrupt store
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")

    resp = _list(client, token)
    assert resp.status_code == 500
    assert resp.json()["detail"] == CORRUPT_DETAIL
    assert str(state_dir) not in resp.text
    assert (state_dir / "push-subscriptions.json").read_bytes() == corrupt


def test_store_error_off_the_thread_maps_to_the_fixed_500(state_dir, monkeypatch):
    push = make_push_service(state_dir)
    client = make_client(state_dir, push_service=push)
    token = pair_device(client, state_dir, label="phone")

    def boom():
        raise StoreError("cannot load /secret/path/push-subscriptions.json: boom")

    monkeypatch.setattr(push._store, "list", boom)
    resp = _list(client, token)
    assert resp.status_code == 500
    assert resp.json()["detail"] == CORRUPT_DETAIL
    assert "/secret/path" not in resp.text


def test_route_answers_503_when_push_is_unavailable(state_dir, monkeypatch):
    def _no_push(*args, **kwargs):
        raise VapidError("vapid misconfigured")

    monkeypatch.setattr(server_module, "WebPushService", _no_push)
    client = make_client(state_dir)
    token = pair_device(client, state_dir, label="phone")
    resp = _list(client, token)
    assert resp.status_code == 503
    assert "Web Push" in resp.json()["detail"]
