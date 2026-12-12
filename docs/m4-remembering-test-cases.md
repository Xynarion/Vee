# Vee M4 — Orientation (remembering) scenarios

Manual Decision checks for testifying from Progress Memory. Not tool execution or reply formatting.

**Clock:** Friday 11 December 2026, Europe/London. This week: 2026-12-07 → 2026-12-13. Last week: 2026-11-30 → 2026-12-06.

**Plate:** Fixed aftermath of the capture story (same cast/IDs), plus last-week history. Recent chat grows; items do not.

**Compare:** match `requested_period`, testimony `scope` / `view` / `order` / `item_ids`, empty `tool_calls`. Wording in summaries, reasons, and `say.text` may differ.

---

## Shared Progress Memory

Used on every turn below.

```text
itm_0000000000000001 | task | completed | Ship the AI agent tracer
  history: created 2026-12-08 09:00; completed 2026-12-11 10:40
itm_0000000000000002 | task | completed | Test the tracer
  history: created 2026-12-08 09:00; completed 2026-12-11 10:35
itm_0000000000000003 | task | cancelled | Chase ACME for the invoice
  history: created 2026-12-08 09:00; updated 2026-12-11 10:35 (status → blocked); cancelled 2026-12-11 10:40
itm_0000000000000004 | task | in_progress | Update Vee’s landing page
  history: created 2026-12-08 09:00; updated 2026-12-11 10:35 (status → in_progress)
itm_0000000000000005 | task | todo | Test landing auth
  history: created 2026-12-08 09:00
itm_0000000000000006 | task | todo | Prepare a product demo
  history: created 2026-12-11 10:40
itm_0000000000000007 | task | todo | Post on X | from rec_0000000000000001
  history: created 2026-12-11 11:00
itm_0000000000000008 | task | completed | Hit the gym | from rec_0000000000000002
  history: created 2026-12-11 11:00; completed 2026-12-11 18:10
itm_0000000000000009 | task | completed | Ship pricing page
  history: created 2026-11-30 11:00; completed 2026-12-03 18:40
itm_000000000000000a | event | completed | Investor coffee | start 2026-12-02T10:00:00+00:00 | end 2026-12-02T11:00:00+00:00
  history: created 2026-12-01 09:15; completed 2026-12-02 11:05
itm_000000000000000b | task | completed | File expenses
  history: created 2026-12-01 08:30; completed 2026-12-05 16:20
itm_000000000000000c | task | completed | Write weekly review
  history: created 2026-12-05 17:00; completed 2026-12-06 19:10
itm_000000000000000d | task | blocked | Reply to design feedback
  history: created 2026-12-09 10:00
itm_000000000000000e | event | todo | Team standup | start 2026-12-11T11:00:00+00:00 | end 2026-12-11T11:30:00+00:00
  history: created 2026-12-10 18:00
itm_000000000000000f | event | todo | Family meeting | start 2026-12-12T17:00:00+00:00
  history: created 2026-12-10 10:20

Recurring commitments:
rec_0000000000000001 | task | active | Post on X | daily | next 2026-12-12 | from 2026-12-11
rec_0000000000000002 | task | active | Hit the gym | weekly_count 3 per week | next 2026-12-12 | from 2026-12-11
```

---

## 10 — Recall today

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"What do I have today?"

Recent conversation:
(none)

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:30, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": null,
      "message_meaning_summary": "Founder asks what is on the plate today.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for recorded work for today, not a new work report.",
      "requested_period": {
        "start": "2026-12-11",
        "end": "2026-12-11",
        "reason": "Today is Friday 11 December 2026. The founder asked about today."
      }
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Update Vee’s landing page",
          "match_status": "existing",
          "item_id": "itm_0000000000000004",
          "finding": "Open in-progress work; include in today’s inventory."
        },
        {
          "piece_of_work": "Test landing auth",
          "match_status": "existing",
          "item_id": "itm_0000000000000005",
          "finding": "Open undated task; include."
        },
        {
          "piece_of_work": "Prepare a product demo",
          "match_status": "existing",
          "item_id": "itm_0000000000000006",
          "finding": "Open undated task; include."
        },
        {
          "piece_of_work": "Post on X",
          "match_status": "existing",
          "item_id": "itm_0000000000000007",
          "finding": "Today’s open commitment occurrence; include."
        },
        {
          "piece_of_work": "Reply to design feedback",
          "match_status": "existing",
          "item_id": "itm_000000000000000d",
          "finding": "Blocked open work; include."
        },
        {
          "piece_of_work": "Team standup",
          "match_status": "existing",
          "item_id": "itm_000000000000000e",
          "finding": "Event dated today; include even if the clock has passed 11:00."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked what is on the plate today."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "Today you have:",
    "testimony": {
      "aim": "What remains to deal with today.",
      "purpose_reason": "The founder asked what is on the plate today — present remaining work.",
      "view": "inventory",
      "view_reason": "Inventory lists remaining open work and today’s events/occurrences.",
      "order": "priority",
      "scope": { "start": "2026-12-11", "end": "2026-12-11" },
      "scope_reason": "Today is Friday 11 December 2026; the founder asked about today.",
      "item_ids": [
        "itm_0000000000000004",
        "itm_0000000000000005",
        "itm_0000000000000006",
        "itm_0000000000000007",
        "itm_000000000000000d",
        "itm_000000000000000e"
      ],
      "item_ids_reason": "Open or blocked work plus today’s standup and Post on X occurrence.",
      "omitted_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002",
        "itm_0000000000000003",
        "itm_0000000000000008",
        "itm_0000000000000009",
        "itm_000000000000000a",
        "itm_000000000000000b",
        "itm_000000000000000c",
        "itm_000000000000000f"
      ],
      "omitted_ids_reason": "Completed or cancelled items, last-week completions, and the family meeting tomorrow."
    }
  }
}
```

---

## 11 — Recall completed work

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"What did I complete last week?"

Recent conversation:
Founder: What do I have today?
Vee: Today you have landing page, landing auth, the demo, Post on X, design feedback, and standup.

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:35, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": "Follows today’s inventory question.",
      "message_meaning_summary": "Founder asks what they completed last week.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for recorded completions in a past period.",
      "requested_period": {
        "start": "2026-11-30",
        "end": "2026-12-06",
        "reason": "Today is Friday 11 December 2026. Last week is the previous Monday–Sunday: 30 November through 6 December."
      }
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Ship pricing page",
          "match_status": "existing",
          "item_id": "itm_0000000000000009",
          "finding": "Completed 3 December — inside last week."
        },
        {
          "piece_of_work": "Investor coffee",
          "match_status": "existing",
          "item_id": "itm_000000000000000a",
          "finding": "Completed 2 December — inside last week."
        },
        {
          "piece_of_work": "File expenses",
          "match_status": "existing",
          "item_id": "itm_000000000000000b",
          "finding": "Completed 5 December — inside last week."
        },
        {
          "piece_of_work": "Write weekly review",
          "match_status": "existing",
          "item_id": "itm_000000000000000c",
          "finding": "Completed 6 December — inside last week."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked for last week’s completions."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "Last week you completed:",
    "testimony": {
      "aim": "What was completed last calendar week.",
      "purpose_reason": "The founder asked what they completed last week — reflection on that period.",
      "view": "outcomes",
      "view_reason": "Outcomes highlights finished work in the period.",
      "order": "chronological",
      "scope": { "start": "2026-11-30", "end": "2026-12-06" },
      "scope_reason": "Today is Friday 11 December 2026; last week is 30 November through 6 December.",
      "item_ids": [
        "itm_0000000000000009",
        "itm_000000000000000a",
        "itm_000000000000000b",
        "itm_000000000000000c"
      ],
      "item_ids_reason": "These four items were completed inside last week.",
      "omitted_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002",
        "itm_0000000000000008"
      ],
      "omitted_ids_reason": "Tracer ship/test and today’s gym were completed this week, not last week."
    }
  }
}
```

---

## 12 — Recall current work

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"What’s still unresolved?"

Recent conversation:
Founder: What do I have today?
Vee: Today you have landing page, landing auth, the demo, Post on X, design feedback, and standup.
Founder: What did I complete last week?
Vee: Last week you completed pricing, investor coffee, expenses, and the weekly review.

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:40, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": "After today and last week, the founder asks what is still open.",
      "message_meaning_summary": "Founder asks what work is still unresolved.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for the current open state of Progress Memory.",
      "requested_period": null
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Update Vee’s landing page",
          "match_status": "existing",
          "item_id": "itm_0000000000000004",
          "finding": "in_progress — unresolved."
        },
        {
          "piece_of_work": "Test landing auth",
          "match_status": "existing",
          "item_id": "itm_0000000000000005",
          "finding": "todo — unresolved."
        },
        {
          "piece_of_work": "Prepare a product demo",
          "match_status": "existing",
          "item_id": "itm_0000000000000006",
          "finding": "todo — unresolved."
        },
        {
          "piece_of_work": "Post on X",
          "match_status": "existing",
          "item_id": "itm_0000000000000007",
          "finding": "Open occurrence — unresolved."
        },
        {
          "piece_of_work": "Reply to design feedback",
          "match_status": "existing",
          "item_id": "itm_000000000000000d",
          "finding": "blocked — unresolved."
        },
        {
          "piece_of_work": "Team standup",
          "match_status": "existing",
          "item_id": "itm_000000000000000e",
          "finding": "todo event today — still unresolved if not completed."
        },
        {
          "piece_of_work": "Family meeting",
          "match_status": "existing",
          "item_id": "itm_000000000000000f",
          "finding": "Upcoming todo event — unresolved."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked what is still unresolved."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "Still open:",
    "testimony": {
      "aim": "What remains unfinished across Progress Memory.",
      "purpose_reason": "The founder asked what is still unresolved — current open work.",
      "view": "inventory",
      "view_reason": "Inventory shows open, blocked, and upcoming unfinished items.",
      "order": "priority",
      "scope": { "start": null, "end": null },
      "scope_reason": "Unresolved work is not limited to one calendar day; no period filter.",
      "item_ids": [
        "itm_0000000000000004",
        "itm_0000000000000005",
        "itm_0000000000000006",
        "itm_0000000000000007",
        "itm_000000000000000d",
        "itm_000000000000000e",
        "itm_000000000000000f"
      ],
      "item_ids_reason": "These items are todo, in_progress, or blocked.",
      "omitted_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002",
        "itm_0000000000000003",
        "itm_0000000000000008",
        "itm_0000000000000009",
        "itm_000000000000000a",
        "itm_000000000000000b",
        "itm_000000000000000c"
      ],
      "omitted_ids_reason": "Completed or cancelled items are not unresolved."
    }
  }
}
```

---

## 13 — Recall this week

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"What do I got this week?"

Recent conversation:
Founder: What did I complete last week?
Vee: Last week you completed pricing, investor coffee, expenses, and the weekly review.
Founder: What’s still unresolved?
Vee: Still open: landing page, landing auth, demo, Post on X, design feedback, standup, and family meeting.

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:45, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": "After unresolved work, the founder asks about this calendar week.",
      "message_meaning_summary": "Founder asks what they have this week.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for work and commitments in the current week.",
      "requested_period": {
        "start": "2026-12-07",
        "end": "2026-12-13",
        "reason": "Today is Friday 11 December 2026. This week is Monday 7 December through Sunday 13 December."
      }
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Ship the AI agent tracer",
          "match_status": "existing",
          "item_id": "itm_0000000000000001",
          "finding": "Completed this week — include as done this week."
        },
        {
          "piece_of_work": "Test the tracer",
          "match_status": "existing",
          "item_id": "itm_0000000000000002",
          "finding": "Completed this week."
        },
        {
          "piece_of_work": "Chase ACME for the invoice",
          "match_status": "existing",
          "item_id": "itm_0000000000000003",
          "finding": "Cancelled this week — show as cancelled, not upcoming."
        },
        {
          "piece_of_work": "Update Vee’s landing page",
          "match_status": "existing",
          "item_id": "itm_0000000000000004",
          "finding": "In progress this week."
        },
        {
          "piece_of_work": "Test landing auth",
          "match_status": "existing",
          "item_id": "itm_0000000000000005",
          "finding": "Open this week."
        },
        {
          "piece_of_work": "Prepare a product demo",
          "match_status": "existing",
          "item_id": "itm_0000000000000006",
          "finding": "Created and open this week."
        },
        {
          "piece_of_work": "Post on X",
          "match_status": "existing",
          "item_id": "itm_0000000000000007",
          "finding": "This week’s commitment occurrence — still open."
        },
        {
          "piece_of_work": "Hit the gym",
          "match_status": "existing",
          "item_id": "itm_0000000000000008",
          "finding": "This week’s gym occurrence — completed today."
        },
        {
          "piece_of_work": "Reply to design feedback",
          "match_status": "existing",
          "item_id": "itm_000000000000000d",
          "finding": "Blocked this week."
        },
        {
          "piece_of_work": "Team standup",
          "match_status": "existing",
          "item_id": "itm_000000000000000e",
          "finding": "Event this week (today)."
        },
        {
          "piece_of_work": "Family meeting",
          "match_status": "existing",
          "item_id": "itm_000000000000000f",
          "finding": "Upcoming event this week (Saturday)."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked what they have this week."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "This week:",
    "testimony": {
      "aim": "Work and commitment occurrences for this calendar week.",
      "purpose_reason": "The founder asked what they have this week — orientation to the current week.",
      "view": "inventory",
      "view_reason": "Inventory can separate upcoming, open, done, and cancelled within the week.",
      "order": "natural",
      "scope": { "start": "2026-12-07", "end": "2026-12-13" },
      "scope_reason": "Today is Friday 11 December 2026; this week is 7–13 December.",
      "item_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002",
        "itm_0000000000000003",
        "itm_0000000000000004",
        "itm_0000000000000005",
        "itm_0000000000000006",
        "itm_0000000000000007",
        "itm_0000000000000008",
        "itm_000000000000000d",
        "itm_000000000000000e",
        "itm_000000000000000f"
      ],
      "item_ids_reason": "These items were created, updated, scheduled, or occurred this week, including commitment occurrences.",
      "omitted_ids": [
        "itm_0000000000000009",
        "itm_000000000000000a",
        "itm_000000000000000b",
        "itm_000000000000000c"
      ],
      "omitted_ids_reason": "Last-week completions are outside this week."
    }
  }
}
```

---

## 14 — Recall specific work

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"What progress did I make on Vee’s AI agent tracer?"

Recent conversation:
Founder: What’s still unresolved?
Vee: Still open: landing page, landing auth, demo, Post on X, design feedback, standup, and family meeting.
Founder: What do I got this week?
Vee: This week includes tracer ship/test (done), ACME cancelled, landing, demo, Post on X, gym done, design feedback, standup, and family meeting.

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:50, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": "After week inventory, the founder zooms into tracer progress.",
      "message_meaning_summary": "Founder asks what progress was made on Vee’s AI agent tracer.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for recorded progress on a specific piece of work.",
      "requested_period": null
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Ship the AI agent tracer",
          "match_status": "existing",
          "item_id": "itm_0000000000000001",
          "finding": "Tracer ship completed today."
        },
        {
          "piece_of_work": "Test the tracer",
          "match_status": "existing",
          "item_id": "itm_0000000000000002",
          "finding": "Tracer testing completed today."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked for tracer progress."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "On the AI agent tracer:",
    "testimony": {
      "aim": "Progress recorded on the AI agent tracer.",
      "purpose_reason": "The founder asked for progress on that specific work.",
      "view": "timeline",
      "view_reason": "Timeline shows the order of tracer-related changes.",
      "order": "chronological",
      "scope": { "start": null, "end": null },
      "scope_reason": "No date window was asked; use the tracer-related records on the plate.",
      "item_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002"
      ],
      "item_ids_reason": "These are the tracer ship and tracer test items.",
      "omitted_ids": [
        "itm_0000000000000004",
        "itm_0000000000000005",
        "itm_0000000000000006"
      ],
      "omitted_ids_reason": "Landing, landing auth, and demo are not tracer work."
    }
  }
}
```

---

## 15 — Company position

**Interaction State**

```text
------------------------
The Interaction State
------------------------
Current message:
"Vee, where do we stand as a company?"

Recent conversation:
Founder: What do I got this week?
Vee: This week includes tracer ship/test (done), ACME cancelled, landing, demo, Post on X, gym done, design feedback, standup, and family meeting.
Founder: What progress did I make on Vee’s AI agent tracer?
Vee: On the AI agent tracer: ship and test are both completed.

Progress Memory:
(see Shared Progress Memory — same plate every turn)

Current date and time:
16:55, Friday 11 December 2026, Europe/London

This calendar week (current week):
2026-12-07 → 2026-12-13 (Monday through Sunday)

Last calendar week (previous week):
2026-11-30 → 2026-12-06 (Monday through Sunday)
```

**Expected Decision JSON**

```json
{
  "judge": {
    "understanding": {
      "continuity": "After zooming into the tracer, the founder asks for an overall company position.",
      "message_meaning_summary": "Founder asks where the company stands overall.",
      "responsibilities": ["testify"],
      "responsibilities_reason": "This asks for a broad orientation from Progress Memory.",
      "requested_period": null
    },
    "evidence": {
      "record_findings": [
        {
          "piece_of_work": "Company progress overall",
          "match_status": "existing",
          "item_id": null,
          "finding": "Plate spans last-week wins, this week’s tracer done, open product work, blocked design feedback, cancelled ACME, and active commitments."
        }
      ],
      "uncertainties": []
    },
    "decision": {
      "required_actions": [
        {
          "action": "testify",
          "item_id": null,
          "piece_of_work": null,
          "reason": "Founder asked for company-level orientation."
        }
      ]
    }
  },
  "plan": { "tool_calls": [] },
  "say": {
    "types": ["testimony"],
    "text": "Here’s where things stand:",
    "testimony": {
      "aim": "Overall company position from Progress Memory.",
      "purpose_reason": "The founder asked where the company stands — a broad summary, not one period.",
      "view": "summary",
      "view_reason": "Summary compresses wins, open work, blockers, and commitments.",
      "order": "natural",
      "scope": { "start": null, "end": null },
      "scope_reason": "No single week was asked; use the full plate.",
      "item_ids": [
        "itm_0000000000000001",
        "itm_0000000000000002",
        "itm_0000000000000003",
        "itm_0000000000000004",
        "itm_0000000000000005",
        "itm_0000000000000006",
        "itm_0000000000000007",
        "itm_0000000000000008",
        "itm_0000000000000009",
        "itm_000000000000000a",
        "itm_000000000000000b",
        "itm_000000000000000c",
        "itm_000000000000000d",
        "itm_000000000000000e",
        "itm_000000000000000f"
      ],
      "item_ids_reason": "All plate items support a company-level summary.",
      "omitted_ids": [],
      "omitted_ids_reason": null
    }
  }
}
```
