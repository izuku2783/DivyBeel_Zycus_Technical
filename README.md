# IT Helpdesk Assistant

A Streamlit chat and review dashboard for the Zycus AI Engineering assessment. The app uses the supplied mock directory, knowledge base, and ticket system.

## Run locally

Use Python 3.11 or later. Install the dependencies, then start the app.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Groq is the default for local testing. Copy `.env.example` to `.env`, fill in `GROQ_API_KEY`, and restart Streamlit after changing the file. The default Groq model is `openai/gpt-oss-20b`. Environment variables override the local file.

If the assessment laptop provides OpenAI, set `LLM_PROVIDER=openai` and use the provisioned `OPENAI_API_KEY`. That provider defaults to `gpt-4o-mini`. Set `LLM_MODEL` to override the selected provider's default model.

The app starts in rules fallback mode if the selected credential is missing. Set `LLM_PROVIDER=rules` to force local classification. Use `HELPDESK_DB_PATH` for a separate SQLite file. The default file is `runtime/helpdesk.sqlite3`.

## Decision flow

1. The employee comes from the mock directory selector. A message cannot change the user or grant access. The app masks recognizable secrets and identifiers before classification, display, or persistence.
2. Configured refusal rules handle direct overrides, third-party access, and requests to bypass endpoint controls. For mixed printer and salary requests, only the IT portion proceeds to classification.
3. The configured model suggests category, urgency, and intent with a strict JSON schema. The request contains the redacted issue, fixed prompt, and schema. Employee directory fields, ticket records, and article bodies stay local. OpenAI requests disable response storage. Groq uses its stateless Responses API. On a missing key, timeout, rate limit, or unusable response, the app uses local category rules. The dashboard identifies the actual source of each decision.
4. Python applies safety and priority rules, then scores approved articles within the resulting category. The configured threshold and lead over the next candidate determine whether an article can be cited. Code renders the approved steps, or escalates without inventing guidance. KB-07 is quarantined and scored only to record why it was withheld.
5. Hardware damage and explicit ticket requests use the mock ticket path. An open Outlook sync ticket for the same employee can be reused. For a timeout after creation, the app looks up the ticket using the same unique request ID and reports whether it was confirmed.
6. SQLite stores the decision, redacted conversation, and references. The lead view shows evidence and supports category, priority, and outcome overrides with a reason. The original decision and each override remain visible. Overrides update the review record. Ticket operations use the ticket workflow.

## Evaluation and demo

```sh
python evaluate.py
```

The default run exercises all 11 cases with a classifier stub and with rules fallback. It also checks provider routing, redaction, timeout recovery, article screening, and audit persistence. `python evaluate.py --live` runs the scenario suite against the configured provider using the synthetic fixtures. The default evaluation requires no key.

Try a macOS VPN disconnect in chat, then review its KB-01 citation. Try a Teams microphone issue and inspect why KB-07 was withheld. Turn on **Simulate ticket timeout** and ask for a new ticket to see the same request ID recover the created ticket.

- [Evaluation output](docs/evaluation.txt)
- [Dashboard screenshot](docs/dashboard.png)
- [AI log](AI_LOG.md)

## Known limitations

- Employee and reviewer selectors simulate trusted sessions. A deployed version needs authentication, role enforcement, access controls, and retention settings.
- Redaction covers configured patterns and common credential formats. Unlabeled or unusual secrets may escape detection. A deployment needs stronger data-loss controls before using real employee messages.
- Retrieval is tuned for the small supplied KB. The score measures term matches. Article approval is a manual trust decision, with a pattern check as backup. Live outage status is outside the mock.
- The ticket mock supports confirmation by request ID. A real integration must provide idempotency or an equivalent reconciliation mechanism. Matching across different submissions is limited to normalized text and the seeded Outlook sync topic.
