"""Dry run of the cloud sign-in: no network, no Google account. $COLAB_PY organic/test_colab_signin.py"""
import json
import os
import sys
import tempfile
import types
from pathlib import Path
from urllib.parse import parse_qs, urlparse

try:
    import colab_cli  # noqa: F401
except ImportError:   # collected by pytest where the CLI isn't installed
    import pytest
    pytest.skip("google-colab-cli is not installed", allow_module_level=True)

home = tempfile.mkdtemp()
os.environ["HOME"] = home
sys.path.insert(0, str(Path(__file__).resolve().parent / "cloud"))
import colab_signin as s  # noqa: E402
from colab_cli import auth  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402

q = parse_qs(urlparse(s.link()).query)
assert q["scope"][0].split() == s.NARROW and q["code_challenge_method"] == ["S256"], q
assert "include_granted_scopes" not in q
assert s.PENDING.stat().st_mode & 0o777 == 0o600


class Fake:
    credentials = types.SimpleNamespace(refresh_token="r", client_id="i", client_secret="p")

    def fetch_token(self, code):
        assert code == "abc"
        return {"scope": " ".join(s.NARROW)}


want = json.loads(s.PENDING.read_text())["verifier"]
assert s.code(" abc\n", make=lambda scopes, verifier: Fake() if verifier == want else None) == s.NARROW
assert s.TOKEN.stat().st_mode & 0o777 == 0o600 and not s.PENDING.exists()
assert str(s.TOKEN) == auth.LEGACY_TOKEN_PATH

# the CLI itself, on a machine without a keyring, takes the file and refreshes with the narrow scopes only
seen = []


def refresh(self, request):
    seen.append(list(self.scopes))
    self.token, self.expiry = "a", None


Credentials.refresh = refresh


def no_keyring(*a, **k):
    raise RuntimeError("no keyring")


auth._get_token_from_keyring = auth._save_token_to_keyring = no_keyring
auth._run_remote_flow = lambda cfg: (_ for _ in ()).throw(AssertionError("asked to sign in again"))
for _ in range(2):   # every command is a new process: the file has to survive the first
    c = auth._get_google_auth_credentials("/nonexistent")
    assert c.token == "a" and s.TOKEN.exists()
assert seen == [s.NARROW, s.NARROW], seen
print("ok")
