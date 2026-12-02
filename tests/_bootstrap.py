"""Test setup: make the server modules importable and keep the tests away from any real server.

Import this module before importing config, sdp_client or main.
"""
import json
import os
import site
import sys
from urllib.parse import parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPS = os.path.join(ROOT, ".deps")
if os.path.isdir(DEPS):
    # addsitedir (not sys.path.insert) so that .pth files of the dependencies are processed
    site.addsitedir(DEPS)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import Config  # noqa: E402

# The real .env has been loaded by config: replace its values so that a test that forgets
# to mock the transport cannot reach, or authenticate against, a real ServiceDesk Plus.
Config.SDP_BASE_URL = "https://sdp.invalid"
Config.SDP_API_KEY = "test-key"
Config.SDP_USERNAME = ""
Config.SDP_PASSWORD = ""
Config.SDP_API_TYPE = "onpremise"
Config.SDP_PORTAL_ID = "1"

import httpx  # noqa: E402

from sdp_client import ServiceDeskPlusClient  # noqa: E402


def json_response(payload, status=200):
    return httpx.Response(status, json=payload)


def input_data(request: httpx.Request):
    """The input_data sent with a request: from the query string of a GET, else from the form body"""
    source = request.url.query.decode() if request.method == "GET" else request.content.decode()
    values = parse_qs(source).get("input_data")
    return json.loads(values[0]) if values else None


def make_client(handler, **attributes) -> ServiceDeskPlusClient:
    """A client whose requests are answered by 'handler'; every request is recorded in client.requests"""
    client = ServiceDeskPlusClient()
    for name, value in attributes.items():
        setattr(client, name, value)
    client.requests = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        client.requests.append(request)
        return handler(request)

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(recording_handler), follow_redirects=True)
    return client
