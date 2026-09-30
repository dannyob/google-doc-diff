"""Tests for `gdoc auth login` running its own OAuth flow (no gog needed)."""

import json
import stat
from types import SimpleNamespace

import pytest
from google_auth_oauthlib.flow import InstalledAppFlow

from google_doc_diff import auth as auth_module
from google_doc_diff.cli import cli

READONLY = {
    "https://www.googleapis.com/auth/documents.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
}


@pytest.fixture
def downloaded_client(tmp_path):
    """An OAuth client JSON as downloaded from the Cloud Console."""
    path = tmp_path / "client_secret_123.json"
    path.write_text(json.dumps({
        "installed": {
            "client_id": "id.apps.googleusercontent.com",
            "client_secret": "GOCSPX-secret-value",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }))
    return path


@pytest.fixture
def fake_flow(monkeypatch):
    """Replace the browser OAuth flow; record the client and scopes asked for."""
    seen = {}

    def from_client_config(client_config, scopes, **kwargs):
        seen["client_config"] = client_config
        seen["scopes"] = list(scopes)
        granted = SimpleNamespace(refresh_token="1//new-refresh", scopes=list(scopes))
        return SimpleNamespace(run_local_server=lambda **kw: granted)

    def from_client_secrets_file(*args, **kwargs):
        raise AssertionError("login must build the flow from the parsed client")

    monkeypatch.setattr(InstalledAppFlow, "from_client_config", staticmethod(from_client_config))
    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", staticmethod(from_client_secrets_file))
    return seen


@pytest.fixture(autouse=True)
def no_real_config_dir(tmp_path, monkeypatch):
    """Keep every test off the real ~/.config/gdoc-diff."""
    monkeypatch.setattr(auth_module, "DEFAULT_CREDS_PATH", tmp_path / "default" / "credentials.json")
    monkeypatch.setattr(auth_module, "DEFAULT_TOKEN_PATH", tmp_path / "default" / "token.json")


def _login(runner, *args):
    result = runner.invoke(cli, ["auth", "login", *args])
    assert result.exit_code == 0, result.output
    return result


def test_readonly_login_requests_only_readonly_scopes(runner, tmp_path, downloaded_client, fake_flow):
    _login(runner, "--readonly", "--client-secrets-file", str(downloaded_client),
           "--config-dir", str(tmp_path / "out"))
    assert set(fake_flow["scopes"]) == READONLY


def test_default_login_keeps_write_scopes_for_push(runner, tmp_path, downloaded_client, fake_flow):
    _login(runner, "--client-secrets-file", str(downloaded_client),
           "--config-dir", str(tmp_path / "out"))
    assert "https://www.googleapis.com/auth/documents" in fake_flow["scopes"]


def test_login_installs_the_downloaded_client_and_token_in_config_dir(
    runner, tmp_path, downloaded_client, fake_flow
):
    out = tmp_path / "out"
    _login(runner, "--readonly", "--client-secrets-file", str(downloaded_client),
           "--config-dir", str(out))

    creds = json.loads((out / "credentials.json").read_text())
    assert creds["client_id"] == "id.apps.googleusercontent.com"
    assert creds["client_secret"] == "GOCSPX-secret-value"
    token = json.loads((out / "token.json").read_text())
    assert token["refresh_token"] == "1//new-refresh"
    assert set(token["scopes"]) == READONLY
    for name in ("credentials.json", "token.json"):
        assert stat.S_IMODE((out / name).stat().st_mode) == 0o600
    assert fake_flow["client_config"]["installed"]["client_secret"] == "GOCSPX-secret-value"


def test_relogin_works_from_the_flat_client_gdoc_wrote(runner, tmp_path, downloaded_client, fake_flow):
    out = tmp_path / "out"
    _login(runner, "--client-secrets-file", str(downloaded_client), "--config-dir", str(out))
    # Second login with no --client-secrets-file reuses the installed client.
    _login(runner, "--readonly", "--config-dir", str(out))
    assert fake_flow["client_config"]["installed"]["client_id"] == "id.apps.googleusercontent.com"
    assert set(fake_flow["scopes"]) == READONLY


def test_login_without_any_client_explains_what_to_do(runner, tmp_path, fake_flow):
    result = runner.invoke(cli, ["auth", "login", "--config-dir", str(tmp_path / "empty")])
    assert result.exit_code == 2
    assert "--client-secrets-file" in result.output


def test_readonly_is_rejected_with_gog_import(runner, tmp_path, downloaded_client, fake_flow):
    token = tmp_path / "gog-token.json"
    token.write_text(json.dumps({"refresh_token": "x"}))
    result = runner.invoke(cli, ["auth", "login", "--readonly", "--import-gog-token", str(token),
                                 "--client-secrets-file", str(downloaded_client)])
    assert result.exit_code == 2
    assert "--readonly" in result.output and "--import-gog-token" in result.output
