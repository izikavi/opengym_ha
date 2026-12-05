"""Motivational messages: facts for a period, and optional AI wording.

Without AI the integration writes its own short messages. With an AI Task
entity selected (Google Gemini, OpenAI, Ollama, ...), Home Assistant's
``ai_task.generate_data`` action words the same facts.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import voluptuous as vol

from . import fun
from .stats import Stats, Workout

_LOGGER = logging.getLogger(__name__)

AI_TIMEOUT = 90
MAX_MESSAGE_LENGTH = 1000

OCCASIONS = {
    "workout": "The person just finished a workout. Congratulate them.",
    "reward": "The person just unlocked one or more milestone rewards. Celebrate it.",
    "summary": "Give the person a recap of their training for the period.",
}


def exercise_label(exercise_id: str, names: dict[str, str]) -> str:
    """Return a readable exercise name."""
    return names.get(exercise_id) or f"exercise {exercise_id}"


def workout_facts(
    workout: Workout,
    stats: Stats,
    names: dict[str, str],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return facts about one workout (webhook details in `extra` win)."""
    facts: dict[str, Any] = {
        "name": workout.name,
        "date": workout.day.isoformat(),
        "duration_min": round(workout.minutes) if workout.minutes else None,
        "sets": workout.sets or None,
        "reps": workout.reps or None,
        "exercises": len(workout.exercises) or None,
        "volume": round(workout.volume, 1) if workout.volume else None,
        "unit": stats.unit,
        "records": [exercise_label(x, names) for x in workout.prs],
    }
    if extra:
        facts.update({k: v for k, v in extra.items() if v not in (None, [], "")})
    if facts.get("volume"):
        facts["comparison"] = fun.comparison(stats.to_kg(facts["volume"]))
    facts.update(
        {
            "week_streak": stats.week_streak,
            "workouts_this_week": stats.workouts_this_week,
            "weekly_goal": stats.weekly_goal,
            "volume_this_week": stats.volume_this_week,
            "volume_this_week_comparison": fun.comparison(stats.to_kg(stats.volume_this_week)),
        }
    )
    return {k: v for k, v in facts.items() if v not in (None, [], "")}


def period_range(stats: Stats, period: str) -> tuple[date, date, str]:
    """Return (first day, last day, label) for a period name."""
    today = stats.today
    if period == "today":
        return today, today, "Today"
    if period == "last_week":
        start = stats.week_start - timedelta(days=7)
        return start, stats.week_start - timedelta(days=1), "Last week"
    if period == "month":
        return stats.month_start, today, "This month"
    if period == "all_time":
        return date.min, today, "So far"
    return stats.week_start, today, "This week"


def period_facts(stats: Stats, period: str, names: dict[str, str]) -> dict[str, Any]:
    """Return facts for a recap of a period."""
    first, last, label = period_range(stats, period)
    workouts = stats.workouts_between(first, last)
    volume = round(sum(w.volume for w in workouts), 1)
    minutes = round(sum(w.minutes or 0 for w in workouts))
    prs = [exercise_label(x, names) for w in workouts for x in w.prs]
    facts: dict[str, Any] = {
        "period": period,
        "label": label,
        "workouts": len(workouts),
        "volume": volume,
        "unit": stats.unit,
        "minutes": minutes,
        "prs": len(prs),
        "pr_exercises": sorted(set(prs))[:10],
        "comparison": fun.comparison(stats.to_kg(volume)),
        "week_streak": stats.week_streak,
        "best_week_streak": stats.best_week_streak,
    }
    if period in ("week", "today"):
        facts["goal"] = stats.weekly_goal
        facts["goal_done"] = stats.workouts_this_week
    if period == "week" and stats.volume_last_week:
        facts["volume_last_week"] = stats.volume_last_week
        facts["volume_change_pct"] = round(
            100 * (volume - stats.volume_last_week) / stats.volume_last_week
        )
    if stats.body_weight:
        facts["body_weight"] = stats.body_weight.weight
        if stats.body_weight.change_30d is not None:
            facts["body_weight_change_30d"] = stats.body_weight.change_30d
    return {k: v for k, v in facts.items() if v not in (None, [], "")}


def builtin_message(kind: str, facts: dict[str, Any]) -> str:
    """Return a message written without AI."""
    if kind == "workout":
        text = fun.workout_message(facts)
        for reward in facts.get("rewards", []):
            text += f" {reward.get('icon', '🏅')} Reward unlocked: {reward['title']}!"
        return text
    if kind == "reward":
        rewards = facts.get("rewards") or [facts]
        return " ".join(fun.reward_message(r) for r in rewards)
    return fun.summary_message(facts)


def build_prompt(
    kind: str,
    facts: dict[str, Any],
    persona: str,
    language: str,
    extra_instructions: str | None = None,
) -> str:
    """Return instructions for the AI Task."""
    lines = [
        f"You are {persona}.",
        "Write one short, motivating notification for someone who tracks their "
        "gym workouts. At most 3 sentences and under 300 characters.",
        f"Write it in the language with code '{language}'.",
        "Plain text only: no markdown, no hashtags, no quotes around it. Emojis are welcome.",
        "Use only the facts below and never invent numbers. Weights are in "
        f"{facts.get('unit', 'kg')}.",
        "If a total weight is given, compare it to something fun of roughly that "
        "weight (an animal, a vehicle, a landmark). A 'comparison' fact, when "
        "present, is one valid option.",
        f"Occasion: {OCCASIONS.get(kind, OCCASIONS['summary'])}",
        f"Facts (JSON): {json.dumps(facts, ensure_ascii=False, default=str)}",
    ]
    if extra_instructions:
        lines.append(f"Extra instructions: {extra_instructions}")
    return "\n".join(lines)


def _clean(text: str) -> str:
    text = text.strip().strip('"').strip()
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[: MAX_MESSAGE_LENGTH - 1].rstrip() + "…"
    return text


async def async_compose(
    hass: HomeAssistant,
    kind: str,
    facts: dict[str, Any],
    *,
    ai_entity: str | None,
    persona: str,
    extra_instructions: str | None = None,
) -> tuple[str, str]:
    """Return (message, source) where source is "ai" or "builtin"."""
    fallback = builtin_message(kind, facts)
    if not ai_entity:
        return fallback, "builtin"
    if not hass.services.has_service("ai_task", "generate_data"):
        _LOGGER.warning(
            "AI messages are enabled but the AI Task integration is not loaded; "
            "using the built-in message"
        )
        return fallback, "builtin"
    instructions = build_prompt(kind, facts, persona, hass.config.language, extra_instructions)
    try:
        async with asyncio.timeout(AI_TIMEOUT):
            response = await hass.services.async_call(
                "ai_task",
                "generate_data",
                {
                    "task_name": f"openGym {kind} message",
                    "entity_id": ai_entity,
                    "instructions": instructions,
                },
                blocking=True,
                return_response=True,
            )
    except (HomeAssistantError, vol.Invalid, TimeoutError) as err:
        _LOGGER.warning("AI message failed, using the built-in one: %s", err)
        return fallback, "builtin"
    data = response.get("data") if isinstance(response, dict) else None
    if isinstance(data, str) and data.strip():
        return _clean(data), "ai"
    _LOGGER.warning("AI message was empty, using the built-in one")
    return fallback, "builtin"
