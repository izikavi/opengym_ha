"""Fun weight comparisons and built-in messages (no AI needed)."""

from __future__ import annotations

import random
from typing import Any

# (approximate weight in kg, singular, plural). Rough, well-known figures:
# good enough for "that's like ...", not for a zoology exam.
COMPARISONS: tuple[tuple[float, str, str], ...] = (
    (4.5, "house cat", "house cats"),
    (30, "golden retriever", "golden retrievers"),
    (100, "giant panda", "giant pandas"),
    (300, "grand piano", "grand pianos"),
    (500, "horse", "horses"),
    (700, "dairy cow", "dairy cows"),
    (1_000, "small car", "small cars"),
    (1_500, "hippo", "hippos"),
    (2_300, "white rhino", "white rhinos"),
    (4_000, "Asian elephant", "Asian elephants"),
    (6_000, "African elephant", "African elephants"),
    (8_000, "T. rex", "T. rexes"),
    (12_000, "school bus", "school buses"),
    (100_000, "blue whale", "blue whales"),
    (180_000, "empty jumbo jet", "empty jumbo jets"),
    (420_000, "International Space Station", "International Space Stations"),
    (7_300_000, "Eiffel Tower", "Eiffel Towers"),
)

# Let a total that is a little under an object's weight still match it.
_TOLERANCE = 0.9


def _article(word: str) -> str:
    return "an" if word[0].lower() in "aeiou" else "a"


def comparison(weight_kg: float | None) -> str | None:
    """Return a phrase like 'about the weight of a horse' for a total in kg."""
    if not weight_kg or weight_kg < COMPARISONS[0][0] * _TOLERANCE:
        return None
    best = COMPARISONS[0]
    for item in COMPARISONS:
        if weight_kg >= item[0] * _TOLERANCE:
            best = item
    kg, singular, plural = best
    ratio = weight_kg / kg
    if ratio < 1.25:
        if singular.startswith(("International", "Eiffel")):
            return f"about the weight of the {singular}"
        return f"about the weight of {_article(singular)} {singular}"
    if ratio < 10:
        count = f"{ratio:.1f}".rstrip("0").rstrip(".")
    else:
        count = f"{round(ratio):,}"
    return f"as heavy as {count} {plural}"


def format_weight(value: float, unit: str) -> str:
    """Format a weight for messages: 975 kg, 12,340 kg, 1.2 t."""
    if unit == "kg" and value >= 100_000:
        return f"{value / 1000:,.0f} t"
    if value >= 100:
        return f"{value:,.0f} {unit}"
    return f"{value:,.1f}".rstrip("0").rstrip(".") + f" {unit}"


_WORKOUT_OPENERS = (
    "Great session!",
    "Workout done!",
    "That's how it's done!",
    "Another one in the books!",
)
_REWARD_OPENERS = ("Reward unlocked:", "New badge:", "Achievement unlocked:")


def workout_message(facts: dict[str, Any], rng: random.Random | None = None) -> str:
    """Build a message for a finished workout."""
    rng = rng or random.Random()
    parts = [f"💪 {rng.choice(_WORKOUT_OPENERS)} {facts.get('name') or 'Workout'}"]
    details = []
    if facts.get("duration_min"):
        details.append(f"{round(facts['duration_min'])} min")
    if facts.get("sets"):
        details.append(f"{facts['sets']} sets")
    if details:
        parts[0] += f" ({', '.join(details)})"
    parts[0] += "."
    unit = facts.get("unit", "kg")
    if facts.get("volume"):
        line = f"You moved {format_weight(facts['volume'], unit)}"
        if facts.get("comparison"):
            line += f", {facts['comparison']}"
        parts.append(line + ".")
    records = facts.get("records") or []
    if records:
        parts.append(f"🏆 New PR: {', '.join(records)}!")
    if facts.get("week_streak"):
        parts.append(f"🔥 Week streak: {facts['week_streak']}.")
    return " ".join(parts)


def reward_message(facts: dict[str, Any], rng: random.Random | None = None) -> str:
    """Build a message for a newly earned reward."""
    rng = rng or random.Random()
    text = f"{facts.get('icon', '🏅')} {rng.choice(_REWARD_OPENERS)} {facts['title']}!"
    if facts.get("description"):
        text += f" {facts['description']}"
    return text


def summary_message(facts: dict[str, Any]) -> str:
    """Build a recap message for a period (week, month, ...)."""
    label = facts.get("label", "This week")
    count = facts.get("workouts", 0)
    if not count:
        text = f"{label} you haven't logged a workout yet. Today is a great day to start! 💪"
        if facts.get("week_streak"):
            text += f" Your {facts['week_streak']}-week streak is waiting."
        return text
    unit = facts.get("unit", "kg")
    workouts = "workout" if count == 1 else "workouts"
    text = f"📊 {label} you did {count} {workouts}"
    if facts.get("volume"):
        text += f" and lifted {format_weight(facts['volume'], unit)}"
        if facts.get("comparison"):
            text += f", {facts['comparison']}"
    text += "."
    if facts.get("minutes"):
        text += f" Time under the bar: {round(facts['minutes'])} min."
    if facts.get("prs"):
        text += f" 🏆 {facts['prs']} new PR{'s' if facts['prs'] != 1 else ''}."
    if facts.get("goal") and facts.get("period") in ("week", "today"):
        done = facts.get("goal_done", count)
        if done >= facts["goal"]:
            text += " Weekly goal smashed! ✅"
        else:
            text += f" {facts['goal'] - done} more to hit your weekly goal."
    if facts.get("week_streak"):
        text += f" 🔥 {facts['week_streak']}-week streak."
    return text
