# Demo Script

A 2–3 minute screen recording. The goal is to show that the system makes a
correct judgment, routes it into a real CRM, and refuses to send anything
without a human — then that it fails loudly when something breaks.

**Total target: 2:45.** If you run long, cut beat 5 (the stats endpoint), not
beat 6 (the failure path). The failure path is the part that distinguishes this
from a demo that only works when everything is fine.

---

## Before you hit record

- [ ] Agent running: `uvicorn agent.main:app --port 8000`
- [ ] n8n running, **both** workflows Active
- [ ] Credentials selected on all flagged nodes
- [ ] Slack open on `#lab-support-alerts`, window already scrolled to the bottom
- [ ] HubSpot open on the Tickets board
- [ ] Terminal ready in the repo root, font size bumped up
- [ ] Clear old demo data so the record is unambiguous:
      `curl -X POST http://localhost:8010/mock/reset` (mock mode), or delete the
      test contact and ticket in HubSpot
- [ ] Browser tabs arranged: n8n, HubSpot, Slack — you will switch between them
      three times, so put them in that order

Windows arrangement matters more than it sounds. Most of the recording is you
switching contexts; if you are hunting for a tab on camera, it reads as fragile.

---

## Beat 1 — What this is (0:00–0:20)

On the architecture diagram in `README.md`.

> "Support requests from labs come in as plain prose, and they range from a
> billing question to 'our QC pipeline has been silently passing bad batches for
> three days'. This pipeline classifies each one, drafts a reply, files it in
> HubSpot, and puts the draft in front of a human before anything goes out."

Trace the diagram left to right with the cursor as you say it. Land on the Slack
box and pause half a beat — that is the point of the whole system.

## Beat 2 — Submit a ticket (0:20–0:45)

Terminal:

```bash
curl -X POST http://localhost:5678/webhook/lab-support-intake \
  -H "Content-Type: application/json" \
  -d @sample-data/one_ticket.json
```

> "This is a real customer message: an HPLC stopped syncing to their LIMS after
> an overnight update, and samples are backing up."

Show the 202 response with the triage result inline.

> "It came back `instrument_integration`, urgency `high`. Note it answered
> immediately — it isn't holding the connection open while it waits for a human."

**Say the category out loud.** A viewer skimming without audio should still see
the classification land, so let the JSON sit on screen for a beat.

## Beat 3 — It landed in HubSpot (0:45–1:15)

Switch to HubSpot, refresh the Tickets board.

> "A contact and a ticket, created and associated. Category, Urgency, and AI
> Summary are custom properties the agent populated — and the ticket is assigned
> by category, so integration issues go to the integrations rep."

Open the ticket. Scroll to the properties panel and let the three custom fields
be visible for a full two seconds. Do not narrate over the scroll; let it read.

## Beat 4 — The human gate (1:15–2:00)

Switch to Slack. The approval message should already be waiting.

> "This is the part that matters. The rep gets everything needed to decide
> without opening HubSpot: who wrote in, what they said, the classification with
> a confidence score, and the proposed reply."

Read one line of the drafted reply aloud, then:

> "Notice what the draft doesn't do. It doesn't guess why the sync broke, and it
> doesn't promise a fix time. Those are constraints in the prompt, and the test
> suite fails the build if a draft makes a commitment we can't keep."

Click **Approve draft**.

> "Approving records the decision and moves the ticket along. It does not email
> the customer. Sending stays a human action."

Switch to n8n Executions and show the paused execution now finished.

> "The workflow was paused on that Slack message the whole time — for as long as
> the rep needed."

## Beat 5 — Volume view (2:00–2:15) — *cut this first if short*

```bash
curl http://localhost:8000/stats
```

> "Every triage is logged, so you get counts by category and urgency and an
> average confidence — enough to spot the model drifting."

## Beat 6 — When it breaks (2:15–2:45)

Stop the agent (Ctrl+C in its terminal), then resubmit the same ticket.

> "Now the triage service is down."

Show the terminal response:

```json
{"status":"error","error":"Triage agent unavailable","detail":"..."}
```

> "The caller gets a 502 with the actual reason — not a 200 that quietly drops
> the ticket, and not a guessed classification. An early version of this
> returned 200 with an empty body on failure, which would have told a lab its
> ticket was accepted when it had been thrown away."

Switch to Slack and show the failure alert.

> "And the error workflow names the failed node, the error, and links the
> execution — and says explicitly that no rep was notified, so whoever reads it
> knows there's a customer still waiting."

**End there.** Do not restart the agent on camera; the failure alert is a
stronger last frame than a green checkmark.

---

## If you have a longer slot

- Run all four sample tickets in a loop and show the spread across categories
  and urgencies — particularly that the calm VerityDx message ranks above the
  angry-sounding one, because urgency is judged on impact rather than tone.
- Show `pytest` running green, then `pytest -m live` hitting the real API.
- Open the **Config** node and show that base URLs, pipeline ids, and the owner
  map are all editable in one place.

## Things that will bite you on camera

| Risk | Prevention |
|---|---|
| Slack message arrives before you switch tabs | Switch to Slack *while* narrating beat 3's last line |
| HubSpot board caches | Hard-refresh before recording; have the ticket URL ready as a fallback |
| Approval opens a new browser tab | Expected — mention it in passing so it does not look like a bug |
| A previous run's ticket confuses the shot | Reset mock state / delete test records first |
| The agent is slow on the first call | Send one throwaway ticket before recording to warm it up |
