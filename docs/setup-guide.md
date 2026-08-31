# Setup Guide

Everything you need to create, click by click. Work through the sections in
order — each one ends with a value you paste somewhere.

You need four things by the end:

| # | Thing | Where it goes | Cost |
|---|---|---|---|
| 1 | OpenAI API key | `.env` | pay-as-you-go, cents |
| 2 | n8n running locally | Docker | free |
| 3 | HubSpot Private App token | n8n credential | free CRM tier |
| 4 | Slack bot token + signing secret | n8n credential | free workspace |

> **Rule for this whole guide:** paste secrets into `.env` (which is gitignored)
> or into n8n's credential manager. Never into a workflow node, a code file, or
> a commit.

---

## 1. OpenAI key and the triage agent

You already have the key. Wire it up:

```bash
cd C:/Users/rushi/Downloads/claude_n_et_n
cp .env.example .env
```

Open `.env` and set `OPENAI_API_KEY=sk-...`. Leave the other values as they are
for now.

Install and run:

```bash
python -m venv venv
./venv/Scripts/python.exe -m pip install -r agent/requirements.txt
./venv/Scripts/python.exe -m uvicorn agent.main:app --port 8000
```

Check it:

```bash
curl http://localhost:8000/healthz
# {"status":"ok","model":"gpt-4o-mini","openai_key_configured":true}
```

If `openai_key_configured` is `false`, the `.env` file was not picked up —
confirm it sits in the repo root, not in `agent/`.

Run the tests:

```bash
./venv/Scripts/python.exe -m pytest           # 15 mocked tests, no key needed
./venv/Scripts/python.exe -m pytest -m live   # 4 real API calls, a few cents
```

---

## 2. n8n via Docker

### 2.1 Start Docker Desktop

Open Docker Desktop from the Start menu and wait for the whale icon to say
"Engine running". Confirm from a terminal:

```bash
docker ps
```

An error mentioning `dockerDesktopLinuxEngine` means the engine has not
finished starting. Wait and retry.

### 2.2 Run n8n

```bash
docker run -d --name n8n \
  -p 5678:5678 \
  -v n8n_data:/home/node/.n8n \
  -e N8N_WEBHOOK_URL=http://localhost:5678/ \
  -e GENERIC_TIMEZONE=Asia/Kolkata \
  n8nio/n8n:2.37.1
```

Two notes, both confirmed against 2.37.1 while building this:

- Use `N8N_WEBHOOK_URL`, not `WEBHOOK_URL`. The old name still works but prints a
  deprecation warning on every boot.
- Do **not** set `N8N_RUNNERS_ENABLED`. It is deprecated in 2.x — n8n explicitly
  asks you to remove it.

The tag is pinned deliberately. n8n 2.x changed workflow JSON shapes from the
1.x line, and the workflow files in `n8n/` were authored against 2.37.1.

Open <http://localhost:5678> and create the local owner account. This account
is local to your machine — any email and password works, and nothing is sent
anywhere.

### 2.3 The one Windows detail that matters

Inside the container, `localhost` means *the container itself*, not your PC.
So the HTTP Request node that calls the triage agent must use:

```
http://host.docker.internal:8000/triage
```

`http://localhost:8000/triage` will fail with a connection-refused error. This
is already set correctly in the workflow JSON; it is written down here because
it is the single most common thing to get stuck on.

### 2.4 Useful commands

```bash
docker logs -f n8n        # follow n8n logs
docker stop n8n           # stop
docker start n8n          # start again, data preserved in the n8n_data volume
docker rm -f n8n          # remove container (the volume survives)
```

---

## 3. HubSpot

### 3.1 Create the account

1. Go to <https://www.hubspot.com/products/crm> and sign up for the free CRM.
2. Complete onboarding. You can skip most prompts; you do not need to connect
   email or a calendar.

### 3.2 Create a Private App and get the token

1. Click the **gear icon** (Settings) in the top navigation bar.
2. In the left sidebar go to **Integrations → Private Apps**.
3. Click **Create a private app**.
4. On the **Basic Info** tab, name it `Lab Support Triage Copilot`.
5. Switch to the **Scopes** tab, click **Add new scope**, and search for and
   tick each of these four:

   | Scope | Why |
   |---|---|
   | `crm.objects.contacts.read` | look up an existing contact by email |
   | `crm.objects.contacts.write` | create or update the contact |
   | `crm.objects.tickets.read` | read tickets back |
   | `crm.objects.tickets.write` | create the ticket and associate it |
   | `crm.objects.owners.read` | look up owner ids for routing (step 3.4) |

   > Without `crm.objects.owners.read`, `GET /crm/v3/owners` returns **403** and
   > you cannot look up the owner ids that step 3.4 needs. Everything else still
   > works — tickets are simply created unassigned.

6. Click **Create app**, then **Continue creating**.
7. Click **Show token**, then **Copy**.
8. Paste it into `.env` as `HUBSPOT_PRIVATE_APP_TOKEN=` (used for the setup
   lookups in step 3.4). You will paste the same token into n8n in step 3.5.

The token starts with `pat-`. It is shown in full only in this screen — if you
lose it, rotate it from the same page.

### 3.3 Create the three custom Ticket properties

The workflow writes three properties that do not exist by default. The
**internal name** must match exactly — the label is cosmetic, the internal name
is what the API uses.

1. Gear icon → **Data Management → Properties**.
2. Set the **Object type** dropdown to **Ticket properties**.
3. Click **Create property** and make each of the following.

**Property 1 — Category** *(edit HubSpot's existing one, don't create a new one)*

HubSpot ships a **built-in** ticket property labelled "Category" whose internal
name is `hs_ticket_category`. Creating your own property labelled "Category"
lands on that same built-in field rather than making a new `category` property —
which is fine, and in fact better: the built-in field appears in HubSpot's
native ticket UI and reporting. **The workflow writes `hs_ticket_category`.**

- Find **Category** in the Ticket properties list and click **Edit**
- Field type: **Dropdown select**
- Options — replace the defaults with these five, where the *internal value*
  must match exactly:

  | Label | Internal value |
  |---|---|
  | Instrument Integration | `instrument_integration` |
  | Data Pipeline | `data_pipeline` |
  | Workflow Config | `workflow_config` |
  | Billing | `billing` |
  | Other | `other` |

**Property 2 — Urgency**

- Label: `Urgency`, internal name exactly `urgency`
- Field type: **Dropdown select**
- Options: `low`, `medium`, `high`, `critical` (internal values in lowercase)

**Property 3 — AI Summary**

- Label: `AI Summary`, internal name exactly `ai_summary`
- Field type: **Single-line text**

> For **Urgency** and **AI Summary**, HubSpot auto-generates an internal name
> from the label and will produce something like `urgency__1` if a similar name
> already exists. Open the internal-name editor and confirm they read exactly
> `urgency` and `ai_summary`. A mismatch is silent until the workflow runs, when
> HubSpot returns 400 `PROPERTY_DOESNT_EXIST`.

Confirm all three landed correctly before moving on:

```bash
TOKEN=$(grep HUBSPOT_PRIVATE_APP_TOKEN .env | cut -d= -f2 | tr -d '"')
curl -s https://api.hubapi.com/crm/v3/properties/tickets \
  -H "Authorization: Bearer $TOKEN" \
  | python -c "import json,sys; [print(r['name'], r.get('options') and [o['value'] for o in r['options']]) for r in json.load(sys.stdin)['results'] if r['name'] in ('hs_ticket_category','urgency','ai_summary')]"
```

You want three lines back: `hs_ticket_category` with the five categories,
`urgency` with the four levels, and `ai_summary`.

### 3.4 Look up your pipeline, stage, and owner IDs

These are account-specific. Do not copy IDs from anywhere else — read yours:

```bash
# Load the token from .env first, or paste it inline
TOKEN=$(grep HUBSPOT_PRIVATE_APP_TOKEN .env | cut -d= -f2)

curl -s https://api.hubapi.com/crm/v3/pipelines/tickets \
  -H "Authorization: Bearer $TOKEN" | python -m json.tool

curl -s https://api.hubapi.com/crm/v3/owners \
  -H "Authorization: Bearer $TOKEN" | python -m json.tool
```

Note down:
- the ticket **pipeline id** (usually `0` on a fresh account)
- the **stage id** you want new tickets to land in (usually `1`, "New")
- your **owner id** from the owners response

On a free solo account there is exactly one owner — you. That is fine: the
Switch node still demonstrates per-category routing, it just routes every
category to the same person until you add teammates.

### 3.5 Add the credential in n8n

1. In n8n, go to **Credentials → Add credential**.
2. Search for and pick **HubSpot App Token**.
3. Paste the `pat-...` token.
4. Name it `HubSpot Lab Support` and save.

This one credential serves both the HubSpot node and the HTTP Request nodes
(those use *Predefined Credential Type → HubSpot App Token*).

---

## 4. Slack

An Incoming Webhook is **not** enough. The approval step in Phase 5 uses the
Slack node's *Send and Wait for Response*, which requires a bot token.

### 4.1 Create the workspace and channel

1. If you do not have one, create a free workspace at <https://slack.com/get-started>.
2. Create a channel named `#lab-support-alerts`.

### 4.2 Create the Slack app

1. Go to <https://api.slack.com/apps> and click **Create New App**.
2. Choose **From scratch**.
3. Name it `Lab Support Triage`, pick your workspace, click **Create App**.

### 4.3 Add bot scopes

1. In the left sidebar click **OAuth & Permissions**.
2. Scroll to **Scopes → Bot Token Scopes**, click **Add an OAuth Scope**, and
   add:

   | Scope | Why |
   |---|---|
   | `chat:write` | post the approval message and error alerts |
   | `users:read` | resolve who responded (optional but harmless) |
   | `users:read.email` | show the responder's email in the output |

### 4.4 Install and copy the token

1. Scroll to the top of **OAuth & Permissions** and click
   **Install to Workspace**, then **Allow**.
2. Copy the **Bot User OAuth Token** — it starts with `xoxb-`.
3. Paste it into `.env` as `SLACK_BOT_TOKEN=`.

### 4.5 Copy the signing secret

1. Left sidebar → **Basic Information**.
2. Under **App Credentials**, find **Signing Secret** and click **Show**, then
   copy it. n8n needs this for the approval flow.

### 4.6 Invite the bot to the channel

In Slack, open `#lab-support-alerts` and type:

```
/invite @Lab Support Triage
```

Without this the bot gets `not_in_channel` when it tries to post.

### 4.7 Add the credential in n8n

1. n8n → **Credentials → Add credential → Slack API**.
2. **Access Token**: the `xoxb-...` bot token.
3. **Signature Secret**: the signing secret from 4.5.
4. Name it `Slack Lab Support` and save.

### 4.8 About the approval buttons

The workflow uses approval **link buttons**, which open a small n8n page in
your browser to record the decision. This works against `http://localhost:5678`
with no extra setup, which is why it is the default here.

If you later want buttons that resolve *inside* Slack without opening a browser
(n8n's "Capture Who Responded" option), Slack has to be able to reach your n8n
over public HTTPS. That means:

1. Expose n8n publicly (ngrok, a cloud host, or n8n Cloud).
2. Restart n8n with `WEBHOOK_URL=https://your-public-host/`.
3. In the Slack app → **Interactivity & Shortcuts** → toggle on → set the
   Request URL to `https://your-public-host/webhook-waiting-slack`.

Not required for the demo. Skip it unless you are deploying for real.

---

## 5. Import the workflows

1. In n8n click **Workflows → Import from File**.
2. Import `n8n/main-workflow.json`.
3. Import `n8n/error-handling-workflow.json`.
4. Open each red-flagged node and pick the credential you created
   (`HubSpot Lab Support` / `Slack Lab Support`) from the dropdown. Imported
   workflows never carry credentials — this step is expected.
5. The main workflow already names the error handler in its saved settings, so
   there is nothing to wire by hand. To confirm: **⋯ menu → Settings → Error
   Workflow** should read *Lab Support Triage Copilot - Error Handler*.
6. Set the workflow variables described in `n8n/README.md` (the HubSpot
   pipeline/stage/owner IDs you looked up in 3.4).
7. Click **Active** to enable the production webhook — on **both** workflows.

> **The error workflow must be Active too.** n8n refuses to run an inactive
> error workflow: it logs `Workflow ... is not active and cannot be executed`
> and the alert is silently lost. This one bit during the build.

> **Re-importing deactivates a workflow.** If you later import an updated
> `main-workflow.json` over the existing one, n8n flips it back to inactive and
> the webhook starts returning 404. Toggle **Active** again after every import.

---

## 6. Verify end to end

```bash
curl -X POST http://localhost:5678/webhook/lab-support-intake \
  -H "Content-Type: application/json" \
  -d @sample-data/one_ticket_crm.json
```

> **Use the `_crm` sample files against real HubSpot.** The spec's sample
> tickets use `.example` email addresses, and HubSpot's email validation rejects
> that TLD outright with `INVALID_EMAIL`. `sample_tickets_crm.json` and
> `one_ticket_crm.json` are the same four tickets with `@<company>.example.com`
> addresses — still an IANA-reserved domain that can never belong to a real
> person, but with a TLD HubSpot accepts. The original files are unchanged and
> are what the test suite uses.

You should see, within a few seconds:

1. A new Contact and associated Ticket in HubSpot, with Category, Urgency, and
   AI Summary populated and an owner assigned.
2. A message in `#lab-support-alerts` containing the AI draft, clearly labeled
   as awaiting approval, with Approve / Reject buttons.
3. The execution listed under **Executions** in n8n, paused at the Slack node
   until you click a button.

To test the failure path, edit the "Call Triage Agent" node's URL to something
invalid, save, re-post the ticket, and confirm an alert lands in Slack naming
the failed node.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| n8n HTTP node: `ECONNREFUSED 127.0.0.1:8000` | Container `localhost` is the container | Use `http://host.docker.internal:8000/triage` |
| `openai_key_configured: false` | `.env` missing or in the wrong folder | It belongs in the repo root |
| HubSpot 400 `PROPERTY_DOESNT_EXIST` | Custom property internal name mismatch | Confirm exactly `hs_ticket_category`, `urgency`, `ai_summary` |
| HubSpot 400 `INVALID_EMAIL` | `.example` addresses from the spec sample data | Use the `_crm` sample files (section 6) |
| HubSpot 400 on the association step | Contact id resolved empty | n8n's HubSpot node returns `vid`, not `id` — the workflow already handles both |
| HubSpot 403 on `/crm/v3/owners` | Missing `crm.objects.owners.read` | Add the scope in 3.2 and reinstall |
| HubSpot 403 elsewhere | Missing scope on the Private App | Re-check the scopes in 3.2 |
| Slack `missing_scope` on `conversations.list` | No `channels:read` | Not needed — the workflow targets the channel by id |
| Slack `not_in_channel` | Bot never invited | `/invite @Lab Support Triage` in the channel |
| Slack `missing_scope` | `chat:write` not granted | Add scope, then **reinstall** the app |
| Approval buttons do nothing | n8n not reachable from the browser | Confirm `WEBHOOK_URL` matches how you open n8n |
| Agent returns 502 | OpenAI call failed | Read the `detail` field; it carries the real error |
