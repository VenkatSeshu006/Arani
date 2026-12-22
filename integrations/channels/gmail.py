"""Read Gmail summaries after browser consent. Never follow redirects with tokens."""
import os
from urllib.parse import quote

import requests

from core.env_setup import save_env_var
from core.oauth_connect import google_client


def read_gmail(root, query="ALL", limit=10, mailbox="INBOX", *, allow_network=False):
    def failed(message):
        return {"ok": False, "error": message, "messages": []}

    if not allow_network:
        return failed("Gmail access is disabled by network settings.")
    token = os.getenv("ARANI_GMAIL_ACCESS_TOKEN")
    if not token:
        return failed("Run /connect gmail first.")
    url = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    params = {"maxResults": max(1, min(int(limit), 25))}
    if mailbox.upper() != "ALL":
        params["labelIds"] = mailbox.upper()
    if query.strip().upper() != "ALL":
        params["q"] = "is:unread" if query.strip().upper() == "UNSEEN" else query.strip()
    try:
        with requests.Session() as session:
            session.trust_env = False

            def get(endpoint, options):
                return session.get(endpoint, headers={"Authorization": "Bearer " + token},
                                   params=options, timeout=15, allow_redirects=False)

            listing = get(url, params)
            if listing.status_code == 401:
                cid, secret = google_client()
                refresh = os.getenv("ARANI_GMAIL_REFRESH_TOKEN")
                if not cid or not refresh:
                    return failed("Gmail needs authorization. Run /connect gmail.")
                form = {"client_id": cid, "grant_type": "refresh_token", "refresh_token": refresh}
                if secret:
                    form["client_secret"] = secret
                renewed = session.post("https://oauth2.googleapis.com/token", data=form,
                                       timeout=15, allow_redirects=False)
                if renewed.status_code != 200 or not renewed.json().get("access_token"):
                    return failed("Google could not renew access. Run /connect gmail.")
                token = renewed.json()["access_token"]
                save_env_var(root, "ARANI_GMAIL_ACCESS_TOKEN", token)
                listing = get(url, params)
            if listing.status_code != 200:
                return failed(f"Gmail returned HTTP {listing.status_code}. Check inbox permission.")
            messages = []
            for item in listing.json().get("messages", [])[:params["maxResults"]]:
                detail = get(url + "/" + quote(item["id"], safe=""), {
                    "format": "metadata", "metadataHeaders": ["Subject", "From", "Date"],
                    "fields": "id,snippet,payload/headers"})
                if detail.status_code != 200:
                    return failed(f"Gmail returned HTTP {detail.status_code} reading a message.")
                data = detail.json()
                headers = {h["name"].lower(): h["value"] for h in data.get("payload", {}).get("headers", [])}
                messages.append({"id": item["id"], "subject": headers.get("subject", ""),
                                 "from": headers.get("from", ""), "date": headers.get("date", ""),
                                 "preview": data.get("snippet", "")[:600]})
            return {"ok": True, "messages": messages, "source": "gmail", "content_is_untrusted": True}
    except (requests.RequestException, ValueError, OSError, TypeError, KeyError, AttributeError):
        return failed("Gmail request failed. Check connectivity or run /connect gmail.")
