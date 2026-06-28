# AI Email Digest

A Python automation that reads your recent Gmail messages, sends them to an LLM, and
returns a **prioritized digest** — each email classified by priority, flagged for whether
it needs action, and summarized in one sentence.

Built to demonstrate the core pattern behind most "AI automation" work: connect to a real
data source, engineer a prompt that forces structured output, call an LLM API, and parse
the result into something usable.

```
=== AI EMAIL DIGEST ===

[MEDIUM] Data Analyst at Mercedes-Benz Group Services Madrid
  From: jobalerts-noreply@linkedin.com
  Job alert: Data Analyst position available at Mercedes-Benz Group Services Madrid.
  No action

[LOW] y2k watch: samples available
  From: noreply@member.alibaba.com
  Available y2k watch samples at Alibaba.
  No action
```

## How it works

```
Gmail (INBOX)
   │  imaplib + email  →  fetch N most recent messages (subject, sender, body)
   ▼
LLM API (Groq / Llama 3.1)
   │  system prompt forces a strict JSON array as output
   ▼
Parsed digest  →  printed to the terminal, sorted by what matters
```

Three moving parts:

1. **`fetch_emails()`** — connects to Gmail over IMAP with an App Password, pulls the most
   recent messages, and extracts a clean text body (handles multipart MIME).
2. **`analyze_emails()`** — builds a single prompt containing all the emails and a **system
   prompt** that instructs the model to return *only* a JSON array with a fixed schema
   (`subject`, `from`, `summary`, `priority`, `action_required`).
3. **`__main__`** — wires them together and prints the digest.

## Tech

- **Python** (stdlib `imaplib` + `email` for Gmail — no heavy dependency)
- **Groq API** (`llama-3.1-8b-instant`) — free tier, OpenAI-compatible chat API
- **python-dotenv** — keeps credentials out of the code
- **uv** — environment + dependency management

> The LLM provider is swappable. The code uses the standard chat-completions shape, so
> moving to Claude (`anthropic`) or OpenAI is a few lines in `analyze_emails()`.

## Setup

1. Enable Gmail 2-Step Verification, then create an **App Password** at
   myaccount.google.com → Security → App passwords.
2. Get a free **Groq API key** at console.groq.com → API Keys.
3. Copy `.env.example` to `.env` and fill in your values:
   ```
   GROQ_API_KEY=your-groq-key
   GMAIL_ADDRESS=you@gmail.com
   GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
   ```
4. Install dependencies:
   ```
   python -m uv sync
   ```

## Run

```
python -m uv run python digest.py
```

## Prompt-engineering notes

The reliability of this tool comes entirely from the **system prompt**. Two choices matter:

- **Fixed schema** — the prompt names every required field, so the JSON is parseable with a
  plain `json.loads()` (no fragile regex scraping of free-form text).
- **"Return ONLY the JSON array"** — without this, chat models wrap output in prose
  ("Here's the analysis…"), which breaks parsing.

`MAX_BODY_CHARS` caps each email body at 500 characters before it reaches the model — this
keeps token cost low and stops one long newsletter from dominating the context.

## Security

- `.env` is gitignored — the API key and Gmail App Password are never committed.
- Read-only against Gmail: the script only fetches, never sends or deletes.
- Email content is sent to the LLM provider for analysis; don't run it against a mailbox
  whose contents you can't share with a third-party API.

## Possible extensions

- Email or Slack the digest on a schedule (cron / Task Scheduler) instead of printing it.
- Filter to `UNSEEN` only, or to a specific label, instead of the whole inbox.
- Add a `category` field (finance, jobs, newsletters…) to the schema for richer triage.
