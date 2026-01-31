import base64
import email.utils
import os
from datetime import datetime
from pathlib import Path

from git import Repo
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# ---------------- CONFIG ---------------- #

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
REPO_PATH = Path("./repo")
ATTACHMENTS_DIR = REPO_PATH / "attachments"

# Gmail search query
GMAIL_QUERY = "has:attachment"

# -------------------------------------- #

def authenticate_gmail():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                "credentials.json", SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open("token.json", "w") as token:
            token.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)


def get_messages(service):
    response = service.users().messages().list(
        userId="me", q=GMAIL_QUERY
    ).execute()
    return response.get("messages", [])


def get_email_metadata(msg):
    headers = msg["payload"]["headers"]
    metadata = {}

    for h in headers:
        name = h["name"].lower()
        if name in {"from", "subject", "date", "message-id"}:
            metadata[name] = h["value"]

    parsed_date = email.utils.parsedate_to_datetime(metadata.get("date", ""))
    metadata["parsed_date"] = parsed_date.isoformat() if parsed_date else ""

    return metadata


def save_attachments(service, msg, metadata):
    saved_files = []

    parts = msg["payload"].get("parts", [])
    for part in parts:
        if part.get("filename") and part.get("body", {}).get("attachmentId"):
            attachment = service.users().messages().attachments().get(
                userId="me",
                messageId=msg["id"],
                id=part["body"]["attachmentId"],
            ).execute()

            data = base64.urlsafe_b64decode(attachment["data"])

            ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)

            filename = part["filename"]
            filepath = ATTACHMENTS_DIR / filename

            with open(filepath, "wb") as f:
                f.write(data)

            saved_files.append(filepath)

    return saved_files


def commit_to_git(repo, files, metadata):
    if not files:
        return

    repo.index.add([str(f) for f in files])

    if not repo.is_dirty():
        return

    commit_message = f"""Add email attachments

From: {metadata.get('from')}
Subject: {metadata.get('subject')}
Message-ID: {metadata.get('message-id')}
Date: {metadata.get('parsed_date')}
"""

    repo.index.commit(commit_message)


def main():
    service = authenticate_gmail()

    if not REPO_PATH.exists():
        raise RuntimeError("Git repo does not exist")

    repo = Repo(REPO_PATH)

    messages = get_messages(service)

    for m in messages:
        msg = service.users().messages().get(
            userId="me", id=m["id"], format="full"
        ).execute()

        metadata = get_email_metadata(msg)
        files = save_attachments(service, msg, metadata)
        commit_to_git(repo, files, metadata)


if __name__ == "__main__":
    main()
