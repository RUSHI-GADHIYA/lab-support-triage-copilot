# Demo Script — 2:45 recording

Read the **bold quoted lines aloud**; everything else is stage direction. Timings
are cumulative, so you can see at a glance whether you are running long.

If you overrun, cut **Beat 5** (stats). Never cut **Beat 6** (the failure path) —
it is the part that separates this from a demo that only works when everything
is fine, and it is the strongest closing frame.

---

## Pre-flight checklist

Run through this **before** you hit record. Every item has bitten a take.

- [ ] **Agent running with the key loaded:**
      `curl http://localhost:8000/healthz` → must show `"openai_key_configured":true`
      (if `false`, the agent started before `.env` existed — restart it)
- [ ] **n8n running:** `docker ps` shows `n8n` up
- [ ] **Both workflows Active** at <http://localhost:5678> — the error handler too,
      or the failure beat produces nothing
- [ ] **Warm-up ticket sent** — post one throwaway ticket now, so the first call on
      camera isn't the slow one
- [ ] **Terminal font enlarged** (Ctrl + `+` a few times) and window sized so the
      JSON response fits without wrapping
- [ ] **Browser tabs in this exact left-to-right order:** n8n → HubSpot Tickets → Slack
- [ ] **Slack** open on `#lab-support-alerts`, scrolled to the bottom
- [ ] **HubSpot** open on the Tickets board, hard-refreshed
- [ ] Notifications silenced; close anything with personal content in the tab bar

Have this command ready to paste (note `one_ticket_crm.json`, not
`one_ticket.json` — HubSpot rejects the `.example` addresses):

```bash
curl -X POST http://localhost:5678/webhook/lab-support-intake \
  -H "Content-Type: application/json" \
  -d @sample-data/one_ticket_crm.json
```

---

## Beat 1 — What this is · 0:00–0:20

*On screen: the architecture diagram in `README.md`. Trace it left to right with
the cursor as you speak.*

> **"Support requests from diagnostics labs arrive as plain prose, and they range
> from a billing question to 'our QC pipeline has been silently passing bad
> batches for three days'. This pipeline reads each one, classifies it, drafts a
> reply, files it in HubSpot, and puts the draft in front of a human before
> anything goes out."**

*Land the cursor on the Slack box and pause for a beat.*

> **"Nothing reaches a customer without a person approving it."**

---

## Beat 2 — Submit a ticket · 0:20–0:45

*Paste the curl command. While it runs:*

> **"This is a real customer message: an Agilent HPLC stopped syncing runs to
> their LIMS after an overnight software update, and samples are backing up."**

*The 202 response appears with the triage result inline. Let it sit on screen for
a full two seconds before speaking — a viewer skimming without audio should still
see the classification land.*

> **"It came back instrument_integration, urgency critical, ninety percent
> confidence. And it answered immediately — it isn't holding the connection open
> while it waits for a human."**

---

## Beat 3 — It landed in HubSpot · 0:45–1:15

*Switch to the HubSpot tab. Refresh. Open the newest ticket.*

> **"A contact and a ticket, created and associated automatically."**

*Scroll to the properties panel. Do not talk over the scroll — let it read.
Hold on Category / Urgency / AI Summary for two full seconds.*

> **"Category, Urgency and AI Summary are ticket properties the agent populated,
> and the ticket is assigned by category — so instrument problems route to
> whoever owns hardware connectivity."**

*Start moving to the Slack tab as you finish this sentence, so the switch feels
continuous rather than a hunt.*

---

## Beat 4 — The human gate · 1:15–2:00

*Slack, `#lab-support-alerts`. The approval message is already waiting.*

> **"This is the part that matters. The rep gets everything needed to decide
> without opening HubSpot: who wrote in, what they said, the classification with a
> confidence score, and the proposed reply."**

*Read one sentence of the drafted reply aloud, then:*

> **"Notice what the draft doesn't do. It doesn't guess why the sync broke, and it
> doesn't promise a fix time. Those are constraints in the prompt, and the test
> suite fails the build if a draft makes a commitment we can't keep."**

*Click **Approve draft**. It opens a small n8n page in the browser — mention this
so it doesn't read as a bug:*

> **"Approving opens n8n's confirmation page — that's the trade-off for running
> entirely on localhost with no public tunnel."**

*Switch to n8n → Executions.*

> **"The workflow was paused on that Slack message the whole time, for as long as
> the rep needed. Approving resumes it and moves the ticket to 'Waiting on
> contact'."**

---

## Beat 5 — Volume view · 2:00–2:15 · *cut this first if running long*

```bash
curl http://localhost:8000/stats
```

> **"Every triage is logged, so you get counts by category and urgency plus
> average confidence and latency — enough to notice the model drifting."**

---

## Beat 6 — When it breaks · 2:15–2:45 · **never cut this**

*Stop the agent with Ctrl+C in its terminal, then resubmit the same ticket.*

> **"Now the triage service is down."**

*The error response appears:*

```json
{"status":"error","error":"Triage agent unavailable","detail":"..."}
```

> **"The caller gets a 502 with the actual reason — not a 200 that quietly drops
> the ticket, and not a guessed classification. An earlier version of this
> returned 200 with an empty body on failure, which would have told a lab its
> ticket was accepted when it had been thrown away. That's the bug I was most glad
> to find."**

*Switch to Slack and show the failure alert.*

> **"And a separate error workflow names the failed node, the error, and links the
> execution — and says explicitly that no rep was notified, so whoever reads it
> knows there's a customer still waiting."**

**End on that frame.** Do not restart the agent on camera. The failure alert is a
stronger last image than a green checkmark.

---

## If you get a longer slot

- Run all four sample tickets in a loop and show the spread. Call out that the
  calm VerityDx message ("hasn't flagged any failed batches in three days") ranks
  **critical** while the polite billing question ranks **low** — urgency is judged
  on impact, not on tone.
- Show `pytest` green, then `pytest -m live` hitting the real API.
- Open the **Config** node: base URLs, pipeline ids and the owner map are all
  editable in one place, with nothing hardcoded in the downstream nodes.
- Open an execution and walk one node's input/output — this is how the `vid` bug
  in the README was found.

## Things that will bite you on camera

| Risk | Prevention |
|---|---|
| First API call is slow | Send a warm-up ticket before recording |
| HubSpot board is cached | Hard-refresh before recording; keep the ticket URL as a fallback |
| Hunting for a browser tab | Fix the tab order in the checklist and stick to it |
| Approval opens a new tab | Expected — say so in the moment (Beat 4) |
| Old tickets confuse the shot | Fine to leave them; a populated board looks realistic |
| Wrong sample file | Use `one_ticket_crm.json`; `.example` addresses are rejected by HubSpot |
