import imaplib
import email
import json
import smtplib
import csv
import datetime
import urllib.request
from groq import Groq
from email.header import decode_header
from email.message import EmailMessage
import os
from dotenv import load_dotenv

load_dotenv(override=True)

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MAX_EMAILS = 10
MAX_BODY_CHARS = 500

# Scoping: standard IMAP criteria (ALL, UNSEEN). Or set GMAIL_QUERY for a Gmail
# search like "is:unread label:Jobs" — if set, it overrides EMAIL_SCOPE.
EMAIL_SCOPE = os.getenv("EMAIL_SCOPE", "UNSEEN")
GMAIL_QUERY = os.getenv("GMAIL_QUERY")

# Routing (both optional — skipped if unset)
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL")
FINANCE_SHEET = os.getenv(
    "FINANCE_SHEET",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "finance_emails.csv"),
)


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
    if GMAIL_QUERY:
        _, data = conn.search(None, "X-GM-RAW", f'"{GMAIL_QUERY}"')
    else:
        _, data = conn.search(None, EMAIL_SCOPE)
    uids = data[0].split()[-max_results:]
    emails = []
    for uid in reversed(uids):
        # BODY.PEEK[] fetches without setting the \Seen flag (keeps unread mail unread)
        _, msg_data = conn.fetch(uid, "(BODY.PEEK[])")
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
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an email assistant. Analyze each email and return a JSON object "
                    'with an "emails" key whose value is an array. Each array item must have: '
                    "subject (string), from (string), summary (1 sentence), "
                    "priority (high/medium/low), action_required (true/false), "
                    "category (one of: finance, jobs, newsletters, personal, other). "
                    "Return ONLY valid JSON, no other text."
                ),
            },
            {"role": "user", "content": f"Analyze these emails:\n{email_block}"},
        ],
    )

    return json.loads(response.choices[0].message.content)["emails"]


def format_digest(results: list[dict]) -> str:
    lines = ["=== AI EMAIL DIGEST ===", ""]
    for r in results:
        action = "ACTION REQUIRED" if r["action_required"] else "No action"
        category = r.get("category", "other")
        lines += [
            f"[{r['priority'].upper()}] ({category}) {r['subject']}",
            f"  From: {r['from']}",
            f"  {r['summary']}",
            f"  {action}",
            "",
        ]
    return "\n".join(lines)


def send_digest(body: str):
    msg = EmailMessage()
    msg["Subject"] = "Your AI Email Digest"
    msg["From"] = GMAIL_ADDRESS
    msg["To"] = GMAIL_ADDRESS
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        smtp.send_message(msg)


def route_to_slack(results: list[dict]) -> int:
    """Push high-priority emails to Slack via an incoming webhook. Returns count sent."""
    if not SLACK_WEBHOOK_URL:
        return 0
    high = [r for r in results if r["priority"].lower() == "high"]
    for r in high:
        text = f":rotating_light: *{r['subject']}*\nFrom: {r['from']}\n{r['summary']}"
        req = urllib.request.Request(
            SLACK_WEBHOOK_URL,
            data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req)
    return len(high)


def route_to_finance_sheet(results: list[dict]) -> int:
    """Append finance emails (receipts/bills/bank) to a local CSV. Returns count logged."""
    finance = [r for r in results if r.get("category", "").lower() == "finance"]
    if not finance:
        return 0
    new_file = not os.path.exists(FINANCE_SHEET)
    with open(FINANCE_SHEET, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["date_logged", "from", "subject", "summary"])
        today = datetime.date.today().isoformat()
        for r in finance:
            writer.writerow([today, r["from"], r["subject"], r["summary"]])
    return len(finance)


if __name__ == "__main__":
    print(f"Fetching emails ({'GMAIL_QUERY' if GMAIL_QUERY else EMAIL_SCOPE})...")
    emails = fetch_emails(MAX_EMAILS)
    if not emails:
        print("No matching emails. Nothing to do.")
        raise SystemExit
    print(f"Analyzing {len(emails)} emails with the LLM...")
    results = analyze_emails(emails)
    digest = format_digest(results)
    print("\n" + digest)
    send_digest(digest)
    print(f"Digest emailed to {GMAIL_ADDRESS}")
    slacked = route_to_slack(results)
    logged = route_to_finance_sheet(results)
    print(f"Routed: {slacked} high-priority to Slack, {logged} finance to {os.path.basename(FINANCE_SHEET)}")