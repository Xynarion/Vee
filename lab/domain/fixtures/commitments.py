"""Brain-dump Scenario 08: an ongoing commitment, recorded with manage_commitments."""

from __future__ import annotations

from typing import Any, Dict

from lab.domain.fixtures.common import Scenario, render_interaction_state, read_turn

ACME_ID = "itm_0000000000000001"
COMMITMENT_TITLE = "Hit the gym"
COMMITMENT_TIMES = 3
VEE_S08_PRIOR_REPLY = "Recorded: Chase Acme overdue invoice moved to tomorrow."
MSG_08_PRIOR = "move the Acme chase to tomorrow"
MSG_08 = "from now on I'm hitting the gym 3 times a week"


def _build_state_08() -> str:
    return render_interaction_state(
        MSG_08,
        read_turn(MSG_08_PRIOR, VEE_S08_PRIOR_REPLY),
        f"{ACME_ID} | task | todo | Chase Acme overdue invoice | due 2026-11-07T23:59:59+00:00",
        "09:15, 6 November 2026",
    )


def build_golden_decision_08() -> Dict[str, Any]:
    """Passing Scenario 08: a new commitment, so one manage_commitments create call."""
    return {
        "judge": {
            "understanding": {
                "continuity": None,
                "message_meaning_summary": (
                    "Founder commits to going to the gym three times a week from now on."
                ),
                "responsibilities": ["witness"],
                "responsibilities_reason": (
                    "The founder is reporting an ongoing commitment, not asking for "
                    "an account of progress."
                ),
            },
            "evidence": {
                "record_findings": [
                    {
                        "piece_of_work": "Gym three times a week",
                        "match_status": "new",
                        "item_id": None,
                        "finding": (
                            "No recurring commitment on record. This repeats weekly, "
                            "so it is a commitment, not a one-off item."
                        ),
                    }
                ],
                "uncertainties": [],
            },
            "decision": {
                "required_actions": [
                    {
                        "action": "create",
                        "item_id": None,
                        "piece_of_work": "Gym three times a week",
                        "reason": "New ongoing commitment reported.",
                    }
                ]
            },
        },
        "plan": {
            "tool_calls": [
                {
                    "name": "manage_commitments",
                    "args": {
                        "action": "create",
                        "title": COMMITMENT_TITLE,
                        "type": "task",
                        "pattern": "weekly_count",
                        "times_per_week": COMMITMENT_TIMES,
                    },
                }
            ]
        },
        "say": {
            "types": ["confirmation"],
            "text": "Recorded: gym, three times a week.",
            "testimony": None,
        },
    }


SCENARIO_08 = Scenario(
    id="brain-dump-08",
    title="Brain-dump / Scenario 08",
    interaction_state=_build_state_08(),
    golden=build_golden_decision_08,
    family="brain-dump",
)
SCENARIOS: Dict[str, Scenario] = {SCENARIO_08.id: SCENARIO_08}
