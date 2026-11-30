"""Smoke tests for the hand-written facade.

These cover the cross-cutting concerns the facade owns on top of the generated
model layer: project_id UUID validation, looking the project up from the API
key, and the project-scoped path factory (exactly one
`/projects/<project_id>/` prefix per resource).
"""

import threading
from unittest.mock import MagicMock, patch

import pytest

from lunogram import Lunogram, ProjectLookupError
from lunogram.utils.reference import client as Reference

PROJECT_ID = "11111111-2222-3333-4444-555555555555"
KEY_PROJECT_ID = "22222222-3333-4444-5555-666666666666"
API_KEY = "test-key"
LOOKUP_URL = "https://console.lunogram.com/api/admin/auth/key"


# --- UUID validation -------------------------------------------------------

def test_valid_uuid_accepted():
    ref = Reference(PROJECT_ID)
    assert ref.project_id == PROJECT_ID


@pytest.mark.parametrize("bad", ["", "not-a-uuid", "1234", None, 123])
def test_invalid_project_id_rejected(bad):
    # Without an API key there is nothing to look the project up with.
    with pytest.raises(ValueError):
        Reference(bad)


def test_client_validates_project_id():
    with pytest.raises(ValueError):
        Lunogram(api_key=API_KEY, project_id="nope")


# --- project lookup ----------------------------------------------------------

@pytest.fixture
def api():
    state = {"lookup_status": 200, "calls": []}

    def fake_request(method, url, data=None, params=None, headers=None):
        state["calls"].append({"method": method, "url": url, "headers": headers})
        resp = MagicMock()
        if url == LOOKUP_URL:
            resp.status_code = state["lookup_status"]
            resp.json.return_value = (
                {"id": "k", "name": "key", "project_id": KEY_PROJECT_ID, "role": "admin"}
                if resp.status_code == 200
                else {"title": "Forbidden", "detail": "this endpoint is only available to api keys"}
            )
        else:
            resp.status_code = 202
            resp.content = b""
        return resp

    with patch("requests.request", side_effect=fake_request):
        yield state


def urls(api):
    return [call["url"] for call in api["calls"]]


def test_project_looked_up_once_from_api_key(api):
    client = Lunogram(API_KEY)

    threads = [
        threading.Thread(target=client.user.events.post, args=([{"name": "evt"}],))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert urls(api).count(LOOKUP_URL) == 1
    assert api["calls"][0]["url"] == LOOKUP_URL
    assert api["calls"][0]["headers"]["Authorization"] == f"Bearer {API_KEY}"
    assert urls(api)[1:] == [
        f"https://console.lunogram.com/api/client/projects/{KEY_PROJECT_ID}/users/events"
    ] * 8
    assert client.reference.project_id == KEY_PROJECT_ID


def test_failed_lookup_raises_and_is_retried(api):
    client = Lunogram(API_KEY)

    api["lookup_status"] = 403
    with pytest.raises(ProjectLookupError) as raised:
        client.user.delete({"identifier": [{"external_id": "u"}]})
    assert raised.value.response.status_code == 403
    assert urls(api) == [LOOKUP_URL]

    api["lookup_status"] = 200
    client.user.delete({"identifier": [{"external_id": "u"}]})
    assert urls(api) == [
        LOOKUP_URL,
        LOOKUP_URL,
        f"https://console.lunogram.com/api/client/projects/{KEY_PROJECT_ID}/users",
    ]


def test_project_id_skips_lookup(api):
    client = Lunogram(API_KEY, PROJECT_ID)
    client.user.delete({"identifier": [{"external_id": "u"}]})
    assert urls(api) == [f"https://console.lunogram.com/api/client/projects/{PROJECT_ID}/users"]


# --- project-scoped path factory ------------------------------------------

ALL_PATHS = [
    ("user.base", lambda r: r.user.base),
    ("user.events", lambda r: r.user.events),
    ("user.scheduled", lambda r: r.user.scheduled),
    ("user.devices", lambda r: r.user.devices),
    ("user.inbox", lambda r: r.user.inbox),
    ("user.inbox_count", lambda r: r.user.inbox_count),
    ("user.inbox_read", lambda r: r.user.inbox_read),
    ("user.inbox_archived", lambda r: r.user.inbox_archived),
    ("organization.base", lambda r: r.organization.base),
    ("organization.events", lambda r: r.organization.events),
    ("organization.users", lambda r: r.organization.users),
    ("organization.scheduled", lambda r: r.organization.scheduled),
    ("organization.inbox", lambda r: r.organization.inbox),
    ("organization.inbox_count", lambda r: r.organization.inbox_count),
    ("organization.inbox_read", lambda r: r.organization.inbox_read),
    ("organization.inbox_archived", lambda r: r.organization.inbox_archived),
    ("push.vapid", lambda r: r.push.vapid),
    ("auth_methods.sessions", lambda r: r.auth_methods.sessions("aaaa")),
]


@pytest.mark.parametrize("name,getter", ALL_PATHS, ids=[n for n, _ in ALL_PATHS])
def test_exactly_one_project_prefix(name, getter):
    ref = Reference(PROJECT_ID)
    url = getter(ref)
    expected = f"/projects/{PROJECT_ID}/"
    # The load-bearing invariant: exactly one project-scoped prefix per resource.
    assert url.count(expected) == 1, f"{name}: expected exactly one prefix in {url!r}"
    assert f"/api/client/projects/{PROJECT_ID}/" in url
    # The endpoint joins cleanly — no doubled slash after the host.
    assert "//api/client/" not in url


def test_paths_are_under_client_api():
    ref = Reference(PROJECT_ID)
    assert ref.user.base.endswith(f"/projects/{PROJECT_ID}/users")
    assert ref.organization.events.endswith(f"/projects/{PROJECT_ID}/organizations/events")


def test_url_endpoint_override():
    ref = Reference(PROJECT_ID, "https://staging.example.com/api")
    assert ref.user.base == f"https://staging.example.com/api/client/projects/{PROJECT_ID}/users"


def test_default_endpoint():
    ref = Reference(PROJECT_ID)
    assert ref.user.base == f"https://console.lunogram.com/api/client/projects/{PROJECT_ID}/users"
