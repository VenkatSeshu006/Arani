"""Tests for RFC 8252 browser OAuth 2.0 + PKCE connect flow."""

from __future__ import annotations

import os
from urllib.parse import parse_qs, urlparse

from core.oauth_connect import OAUTH_PROVIDERS, build_auth_url, generate_pkce_pair, start_browser_oauth


def test_pkce_and_auth_url_structure():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert "=" not in challenge

    url = build_auth_url(
        OAUTH_PROVIDERS["gmail"],
        client_id="cid-123",
        redirect_uri="http://127.0.0.1:55555/callback",
        state="state-xyz",
        code_challenge=challenge,
    )
    qs = parse_qs(urlparse(url).query)
    assert qs["client_id"] == ["cid-123"]
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["state"] == ["state-xyz"]
    assert "gmail.readonly" in qs["scope"][0]


def test_start_browser_oauth_guides_when_client_id_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    res = start_browser_oauth("gmail", tmp_path, open_browser=False)
    assert res["ok"] is False
    assert res["needs_client_id"] is True
    assert res["client_id_env"] == "GOOGLE_OAUTH_CLIENT_ID"
    assert "console.cloud.google.com" in res["console_url"]


def test_start_browser_oauth_unknown_provider(tmp_path):
    res = start_browser_oauth("unknownsvc", tmp_path, open_browser=False)
    assert res["ok"] is False
    assert "No OAuth provider" in res["error"]
