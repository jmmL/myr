#!/usr/bin/env python3
"""Sign the Colab CLI in from a cloud session, with less access than `colab` asks for by itself.

  $COLAB_PY organic/cloud/colab_signin.py link          # prints the sign-in address to open
  $COLAB_PY organic/cloud/colab_signin.py code CODE     # the code Google then shows: stores the sign-in for `colab`
  $COLAB_PY organic/cloud/colab_signin.py forget        # revokes it at Google and deletes it
COLAB_PY is the Python that google-colab-cli is installed in (pip install google-colab-cli==0.8.1).

Asked for: Colab itself and the account's email address. Not asked for, though `colab` would: cloud-platform (all of Google Cloud)
and drive.file. --full asks for the CLI's own list, only if Colab turns the narrow one down.
The sign-in is one file, ~/.config/colab-cli/token.json (owner-only), where the CLI looks when there is no system keyring. It never
goes into git, /mnt/project-files or the rented machine, and nothing here prints it. The code is good once, for a few minutes, and
only together with a secret that `link` keeps here, so seeing it in a chat is no use to anyone else.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

NARROW = ["https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/colaboratory"]
TOKEN = Path.home() / ".config/colab-cli/token.json"   # colab_cli.auth.LEGACY_TOKEN_PATH
PENDING = Path.home() / ".config/colab-cli/pending.json"
REVOKE = "https://oauth2.googleapis.com/revoke"


def private(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(path, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f)


def flow(scopes, verifier=None):
    """The CLI's own OAuth client and copy-and-paste redirect."""
    from importlib import resources

    from colab_cli.auth import REMOTE_REDIRECT_URI
    from google_auth_oauthlib.flow import InstalledAppFlow

    cfg = json.loads(resources.files("colab_cli").joinpath("oauth_config.json").read_text())
    f = InstalledAppFlow.from_client_config(cfg, scopes, code_verifier=verifier, autogenerate_code_verifier=verifier is None)
    f.redirect_uri = REMOTE_REDIRECT_URI
    return f


def link(full=False):
    if full:
        from colab_cli.auth import PUBLIC_SCOPES as scopes
    else:
        scopes = NARROW
    f = flow(list(scopes))
    url, _ = f.authorization_url(prompt="consent", token_usage="remote")
    private(PENDING, {"verifier": f.code_verifier, "scopes": list(scopes), "made": time.time()})
    return url


def code(value, make=flow):
    p = json.loads(PENDING.read_text())
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"   # Google may grant less, or add openid
    f = make(None, p["verifier"])
    token = f.fetch_token(code=value.strip())
    got = token.get("scope")
    got = got.split() if isinstance(got, str) else list(got or p["scopes"])
    c = f.credentials
    if not c.refresh_token:
        raise SystemExit("Google sent no refresh token: make a new link")
    if NARROW[1] not in got:
        raise SystemExit("Colab access was not granted: make a new link and leave its box ticked")
    private(TOKEN, {"type": "authorized_user", "client_id": c.client_id, "client_secret": c.client_secret,
                    "refresh_token": c.refresh_token, "scopes": got})
    PENDING.unlink()
    return got


def forget():
    import requests

    if TOKEN.exists():
        r = requests.post(REVOKE, data={"token": json.loads(TOKEN.read_text())["refresh_token"]}, timeout=30)
        TOKEN.unlink()
        print("revoked at Google and deleted here" if r.ok else
              f"deleted here, but Google answered {r.status_code}: remove it at https://myaccount.google.com/connections")
    else:
        print("no sign-in stored here")
    PENDING.unlink(missing_ok=True)


def main(args):
    if args[:1] == ["link"] and args[1:] in ([], ["--full"]):
        print(link(full=bool(args[1:])))
    elif args[:1] == ["code"] and len(args) == 2:
        print("signed in; granted:", " ".join(s.rsplit("/", 1)[-1] for s in code(args[1])))
    elif args == ["forget"]:
        forget()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
