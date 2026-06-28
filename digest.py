import imaplib
import email
import json
from groq import Groq
from email.header import decode_header
import os
from dotenv import load_dotenv

load_dotenv(override=True)

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MAX_EMAILS = 10
MAX_BODY_CHARS = 500


def _connect() -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL("imap.gmail.com")
    conn.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
    return conn


def _decode(value):
    if value is None:
        return ""
    decoded, enc = decode_header(value)[0]
    if isinstance(decoded, bytes):
        return decoded.decode(enc or "utf-8", errors="ignore")
    return decoded


def _body(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                return payload.decode("utf-8", errors="ignore")[:MAX_BODY_CHARS]
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode("utf-8", errors="ignore")[:MAX_BODY_CHARS]
    return ""


def fetch_emails(max_results: int = MAX_EMAILS) -> list[dict]:
    conn = _connect()
    conn.select("INBOX")
    _, data = conn.search(None, "ALL")
    uids = data[0].split()[-max_results:]
    emails = []
    for uid in reversed(uids):
        _, msg_data = conn.fetch(uid, "(RFC822)")
        msg = email.message_from_bytes(msg_data[0][1])
        emails.append({
            "subject": _decode(msg["subject"]),
            "from": _decode(msg["from"]),
            "date": msg["date"],
            "body": _body(msg),
        })
    conn.logout()
    return emails

def analyze_emails(emails: list[dict]) -> list[dict]:
    client = Groq(api_key=GROQ_API_KEY)

    email_block = ""
    for i, e in enumerate(emails, 1):
        email_block += f"""
Email {i}:
Subject: {e['subject']}
From: {e['from']}
Date: {e['date']}
Body: {e['body']}
---"""

    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        max_tokens=1024,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an email assistant. Analyze each email and return a JSON array. "
                    "Each item must have: subject (string), from (string), "
                    "summary (1 sentence), priority (high/medium/low), action_required (true/false). "
                    "Return ONLY the JSON array, no other text."
                ),
            },
            {"role": "user", "content": f"Analyze these emails:\n{email_block}"},
        ],
    )

    return json.loads(response.choices[0].message.content)


if __name__ == "__main__":
    print("Fetching emails...")
    emails = fetch_emails(5)
    print(f"Analyzing {len(emails)} emails with Claude...")
    results = analyze_emails(emails)
    print("\n=== AI EMAIL DIGEST ===\n")
    for r in results:
        action = "ACTION REQUIRED" if r["action_required"] else "No action"
        print(f"[{r['priority'].upper()}] {r['subject']}")
        print(f"  From: {r['from']}")
        print(f"  {r['summary']}")
        print(f"  {action}\n")