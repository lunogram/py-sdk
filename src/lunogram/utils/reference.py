import threading
from uuid import UUID

import requests

# Default Client API endpoint. Includes the `/api` prefix; the `/client/...`
# path is appended onto it. Override per-client with `url_endpoint` (e.g. to
# point at a staging environment) — the same role as the JS SDK's `urlEndpoint`.
DEFAULT_ENDPOINT = "https://console.lunogram.com/api"

# Management API endpoint through which an API key looks up the project it is
# scoped to. It is not part of the vendored Client API spec.
CURRENT_API_KEY_PATH = "admin/auth/key"

# Every authenticated Client API endpoint is scoped to a single project and
# addressed with a `/projects/<project_id>/` path segment, so callers never pass
# the project per request. The project is either supplied when the Lunogram
# client is constructed or looked up from the API key on first use.


class ProjectLookupError(Exception):
    """Raised when the project an API key belongs to cannot be looked up.

    `response` is the failed HTTP response. Only API keys can look up their
    project; pass `project_id` to the client for any other credential.
    """

    def __init__(self, message: str, response: requests.Response):
        super().__init__(message)
        self.response = response


def _api_base(url_endpoint: str | None) -> str:
    # The API always lives under `/api/...`. Accept the endpoint with or without
    # a trailing `/api` (mirrors the JS SDK's `urlEndpoint` handling) and always
    # re-add it, so the resource paths join cleanly with no missing or doubled
    # segments.
    endpoint = (url_endpoint or DEFAULT_ENDPOINT).rstrip("/")
    if endpoint.endswith("/api"):
        endpoint = endpoint[: -len("/api")]
    return f"{endpoint}/api/"


def _validate_project_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty string")

    try:
        UUID(project_id)
    except (ValueError, AttributeError, TypeError):
        raise ValueError(f"project_id must be a valid UUID, got: {project_id!r}")

    return project_id


# API reference

class _user:
    def __init__(self, project: str):
        self.base = project + 'users'
        self.events = project + 'users/events'
        self.scheduled = project + 'users/scheduled'
        self.devices = project + 'users/devices'
        self.inbox = project + 'users/inbox'
        self.inbox_count = project + 'users/inbox/count'
        self.inbox_read = project + 'users/inbox/read'
        self.inbox_archived = project + 'users/inbox/archived'

class _org:
    def __init__(self, project: str):
        self.base = project + 'organizations'
        self.events = project + 'organizations/events'
        self.users = project + 'organizations/users'
        self.scheduled = project + 'organizations/scheduled'
        self.inbox = project + 'organizations/inbox'
        self.inbox_count = project + 'organizations/inbox/count'
        self.inbox_read = project + 'organizations/inbox/read'
        self.inbox_archived = project + 'organizations/inbox/archived'

class _push:
    def __init__(self, project: str):
        self.vapid = project + 'push/vapid'

class _auth_methods:
    def __init__(self, project: str):
        self._project = project

    def sessions(self, auth_method_id: str) -> str:
        return self._project + f'auth-methods/{auth_method_id}/sessions'

class client:
    """Builds the project-scoped Client API URLs.

    Without `project_id`, the project is looked up from `api_key` the first time
    a URL is built and cached for the client's lifetime. A failed lookup raises
    `ProjectLookupError` and is not cached, so the next request retries it.
    """

    def __init__(self, project_id: str | None = None, url_endpoint: str | None = None,
                 api_key: str | None = None):
        if project_id is None or project_id == "":
            if not api_key:
                raise ValueError("project_id is required when no api_key is given")
            self._project_id = None
        else:
            self._project_id = _validate_project_id(project_id)

        self._api_key = api_key
        self._api_base = _api_base(url_endpoint)
        self._lock = threading.Lock()

    @property
    def project_id(self) -> str:
        if self._project_id is None:
            # Concurrent first callers share one lookup.
            with self._lock:
                if self._project_id is None:
                    self._project_id = self._lookup_project_id()
        return self._project_id

    def _lookup_project_id(self) -> str:
        response = requests.request(
            "GET",
            self._api_base + CURRENT_API_KEY_PATH,
            headers={
                'Accept': 'application/json',
                'Authorization': f"Bearer {self._api_key}",
            },
        )
        if not (200 <= response.status_code < 300):
            raise ProjectLookupError(
                f"looking up the API key's project failed with HTTP {response.status_code}; "
                "pass project_id to skip the lookup",
                response,
            )

        try:
            return _validate_project_id(response.json().get("project_id"))
        except (ValueError, AttributeError) as e:
            raise ProjectLookupError(f"API key lookup returned no valid project_id: {e}", response) from e

    def _project(self) -> str:
        # e.g. https://console.lunogram.com/api/client/projects/<project_id>/
        return f"{self._api_base}client/projects/{self.project_id}/"

    @property
    def user(self) -> _user:
        return _user(self._project())

    @property
    def organization(self) -> _org:
        return _org(self._project())

    @property
    def push(self) -> _push:
        return _push(self._project())

    @property
    def auth_methods(self) -> _auth_methods:
        return _auth_methods(self._project())
