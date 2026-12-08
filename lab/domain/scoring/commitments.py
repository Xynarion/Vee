"""Scenario 08 evaluator: one manage_commitments create call for 'gym 3 times a week'."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from lab.domain.fixtures.commitments import COMMITMENT_TIMES
from lab.domain.scoring.common import (
    FAIL,
    PASS,
    build_actions as _actions,
    collect_calls as _calls,
    check as _check,
    evaluate_say_hygiene as _eval_say_hygiene,
    find_finding_for as _finding_for,
    collect_findings as _findings,
    has_needles as _has_needles,
    normalize_plan as _normalize_plan,
    say as _say,
)


def _eval_judge_08(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    understanding = (data.get("judge") or {}).get("understanding") or {}
    responsibilities = understanding.get("responsibilities") or []
    findings = _findings(data)
    actions = _actions(data)
    gym = _finding_for(("gym",), findings)
    create = next(
        (
            a
            for a in actions
            if a.get("action") == "create" and _has_needles(a.get("piece_of_work"), ("gym",))
        ),
        None,
    )
    stray = [a.get("action") for a in actions if a.get("action") not in {"create"}]
    return [
        _check(
            "responsibility",
            "Witnessing, or witnessing and testifying",
            PASS if "witness" in responsibilities else FAIL,
            [["witness"], ["witness", "testify"]],
            responsibilities,
            "The founder is reporting an ongoing commitment.",
        ),
        _check(
            "gym_new",
            "The gym commitment is new work",
            PASS if (gym or {}).get("match_status") == "new" else FAIL,
            {"match_status": "new"},
            gym,
            "No commitment exists yet, so the work is new.",
        ),
        _check(
            "create_action",
            "Create, nothing else",
            PASS if create is not None and not stray else FAIL,
            {"action": "create"},
            {"create": create, "other_actions": stray},
            "Only a create action is needed for a new commitment.",
        ),
    ]


def _match_gym_commitment(call: Dict[str, Any]) -> Tuple[bool, str]:
    if call.get("name") != "manage_commitments":
        return False, "wrong tool"
    args = call.get("args") or {}
    if args.get("action") != "create":
        return False, f"action {args.get('action')!r} is not create"
    if not _has_needles(args.get("title"), ("gym",)):
        return False, f"title {args.get('title')!r} is not about the gym"
    if args.get("pattern") != "weekly_count":
        return False, f"pattern {args.get('pattern')!r} is not weekly_count"
    if args.get("times_per_week") != COMMITMENT_TIMES:
        return False, f"times_per_week {args.get('times_per_week')!r} is not {COMMITMENT_TIMES}"
    if args.get("type") != "task":
        return False, f"type {args.get('type')!r} is not task"
    return True, "ok"


def _eval_plan_08(data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], float, float, float, List[str]]:
    calls = [c for c in _calls(data) if isinstance(c, dict)]
    matched = [c for c in calls if _match_gym_commitment(c)[0]]
    hit = matched[0] if matched else None
    reason = (
        "ok"
        if hit
        else (_match_gym_commitment(calls[0])[1] if calls else "missing")
    )
    extras = [c for c in calls if c is not hit]
    checks = [
        _check(
            "create_commitment",
            "Create the gym commitment",
            PASS if hit else FAIL,
            {
                "name": "manage_commitments",
                "action": "create",
                "pattern": "weekly_count",
                "times_per_week": COMMITMENT_TIMES,
            },
            hit,
            "manage_commitments create with weekly_count, 3 a week."
            if hit
            else f"Required call missing or wrong ({reason}).",
        ),
        _check(
            "no_extra",
            "No unintended extra tool calls",
            PASS if not extras else FAIL,
            0,
            len(extras),
            "A one-off add_item for the same work would be a duplicate.",
        ),
    ]
    correct = 1 if hit else 0
    precision = (correct / len(calls)) if calls else 0.0
    recall = float(correct)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    checks.append(
        _check(
            "plan_f1",
            "Plan precision / recall",
            PASS if precision == 1 and recall == 1 else FAIL,
            {"precision": 1, "recall": 1, "f1": 1},
            {"precision": precision, "recall": recall, "f1": f1, "generated": len(calls)},
            "Exactly one commitment call is the correct plan.",
        )
    )
    return checks, precision, recall, f1, _normalize_plan(calls)


def _eval_say_08(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    say = _say(data)
    types = say.get("types") or []
    text = say.get("text") or ""
    type_ok = "confirmation" in types and "testimony" not in types and "clarification" not in types
    checks = [
        _check(
            "response_type",
            "Confirmation of the commitment",
            PASS if type_ok else FAIL,
            ["confirmation"],
            types,
            "A recorded commitment is confirmed, not questioned or testified.",
        )
    ]
    checks.extend(_eval_say_hygiene(text, say.get("testimony"), allow_testimony=False))
    return checks


EVALUATORS = {"brain-dump-08": (_eval_judge_08, _eval_plan_08, _eval_say_08)}
