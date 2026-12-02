"""Test setup: make the server modules importable and keep the tests away from any real server.

Import this module before importing config, sdp_client or main.
"""
import os
import site
import sys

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
