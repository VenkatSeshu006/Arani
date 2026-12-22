import json
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import arani
from core import oauth_connect as oauth
from integrations.channels.gmail import read_gmail


def test_terminal_web_only(monkeypatch, tmp_path):
    assert arani._resolve_nl_slash_intent("Please connect my Gmail account") == "/connect gmail"
    monkeypatch.setattr(oauth, "google_client", lambda: ("", ""))
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    opened = Mock(return_value=True)
    monkeypatch.setattr(oauth.webbrowser, "open", opened)
    assert arani._handle_slash_command("/connect gmail", None, [], None, tmp_path)
    opened.assert_called_once_with("https://mail.google.com/", new=2)
    assert not (tmp_path / ".env").exists()


def test_desktop_consent_and_refresh(monkeypatch, tmp_path):
    for key in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
                "ARANI_GMAIL_ACCESS_TOKEN", "ARANI_GMAIL_REFRESH_TOKEN"):
        monkeypatch.setenv(key, "")
    monkeypatch.setattr(oauth.Path, "home", lambda: tmp_path)
    folder = tmp_path / ".arani"
    folder.mkdir()
    (folder / "google-client.json").write_text(json.dumps({
        "installed": {"client_id": "demo.apps.googleusercontent.com"}}))

    def consent(url, new):
        params = parse_qs(urlsplit(url).query)
        assert params["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]
        assert params["code_challenge_method"] == ["S256"]
        callback = params["redirect_uri"][0]
        assert urlsplit(callback).hostname == "127.0.0.1"
        query = urlencode({"state": params["state"][0], "code": "fake"})
        with build_opener(ProxyHandler({})).open(callback + "?" + query, timeout=4) as response:
            assert response.status == 200
        return True

    monkeypatch.setattr(oauth.webbrowser, "open", consent)
    monkeypatch.setattr(oauth, "exchange_code_for_token", Mock(return_value={
        "access_token": "test-access", "refresh_token": "test-refresh"}))
    result = oauth.start_browser_oauth("gmail", tmp_path)
    assert result["ok"] and "test-access" not in str(result)
    assert "test-refresh" in (tmp_path / ".env").read_text()
    session = MagicMock()
    monkeypatch.setattr("requests.Session", lambda: session)
    client = session.__enter__.return_value
    assert not read_gmail(tmp_path)["ok"]
    client.get.assert_not_called()
    client.get.side_effect = [
        Mock(status_code=401),
        Mock(status_code=200, json=lambda: {"messages": [{"id": "42"}]}),
        Mock(status_code=200, json=lambda: {"snippet": "hello"}),
    ]
    client.post.return_value = Mock(status_code=200, json=lambda: {"access_token": "renewed"})
    result = read_gmail(tmp_path, "UNSEEN", allow_network=True)
    assert result["messages"][0]["preview"] == "hello"
    assert client.get.call_args.kwargs["headers"]["Authorization"] == "Bearer renewed"
    assert "renewed" in (tmp_path / ".env").read_text()
