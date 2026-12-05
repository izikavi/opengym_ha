"""Tests for the pure stats, rewards and fun helpers."""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import hmac

from custom_components.opengym_tracker.fun import comparison, format_weight
from custom_components.opengym_tracker.messages import builtin_message, period_facts
from custom_components.opengym_tracker.rewards import (
    REWARDS_BY_ID,
    evaluate_rewards,
    next_rewards,
)
from custom_components.opengym_tracker.stats import (
    StreakSettings,
    compute_stats,
    parse_workout,
)
from custom_components.opengym_tracker.webhook import verify_signature

from .conftest import NOW, TZ, make_state, make_workout

SETTINGS = StreakSettings(weekly_goal=3, first_weekday=0, max_freezes=2)


def test_compute_stats() -> None:
    """Totals, periods, plan and body weight."""
    stats = compute_stats(make_state(), NOW, SETTINGS)
    assert stats.unit == "kg"
    assert stats.total_workouts == 17  # the deleted one is ignored
    assert stats.week_start == date(2026, 11, 30)
    assert stats.workouts_this_week == 2
    assert stats.workouts_last_week == 3
    assert stats.workouts_this_month == 1  # 2 December
    assert stats.volume_this_week == 6000
    assert stats.volume_total == 51000
    assert stats.minutes_this_week == 120
    assert stats.prs_total == 3
    assert stats.prs_this_week == 0
    assert not stats.trained_today
    assert stats.goal_progress == 67
    assert not stats.goal_met
    assert stats.last_workout is not None
    assert stats.last_workout.day == date(2026, 12, 2)
    assert stats.last_workout.sets == 3  # warm-up and unfinished sets skipped
    assert stats.last_workout.reps == 24
    assert stats.plan_label == "Legs"  # dayPlan wins over the weekly plan
    assert stats.body_weight is not None
    assert stats.body_weight.weight == 80.0
    assert stats.body_weight.change_7d == -0.5
    assert stats.body_weight.change_30d == -2.0


def test_week_streak_with_freeze() -> None:
    """A missed week spends a freeze earned after 4 weeks."""
    stats = compute_stats(make_state(), NOW, SETTINGS)
    assert stats.week_streak == 8
    assert stats.best_week_streak == 8
    assert stats.freezes_available == 1
    assert stats.this_week_counts
    frozen = [week.start for week in stats.weeks if week.frozen]
    assert frozen == [date(2026, 11, 2)]
    assert stats.goal_weeks == 3


def test_week_streak_without_freezes() -> None:
    """With no freezes the missed week resets the streak."""
    stats = compute_stats(make_state(), NOW, StreakSettings(weekly_goal=3, max_freezes=0))
    assert stats.week_streak == 4
    assert stats.best_week_streak == 4


def test_streak_requires_goal() -> None:
    """Only weeks that hit the goal count."""
    stats = compute_stats(make_state(), NOW, StreakSettings(weekly_goal=3, requires_goal=True))
    # Goal met in the weeks of 23 Nov only (16 Nov had 2): current week still open.
    assert stats.week_streak == 1


def test_sunday_week_start() -> None:
    """Weeks can start on Sunday."""
    stats = compute_stats(make_state(), NOW, StreakSettings(first_weekday=6))
    assert stats.week_start == date(2026, 11, 29)


def test_current_week_does_not_break_streak() -> None:
    """An empty current week keeps last week's streak."""
    stats = compute_stats(make_state(), NOW + timedelta(days=2), SETTINGS)
    assert stats.week_start == date(2026, 12, 7)
    assert stats.week_streak == 8
    assert not stats.this_week_counts


def test_parse_is_defensive() -> None:
    """Odd data does not crash the parser."""
    assert parse_workout({"id": "x"}, TZ) is None
    assert parse_workout("nope", TZ) is None
    workout = parse_workout(
        {"id": 5, "d": "2026-12-01", "vol": None, "entries": [{"sets": [{"w": "50", "r": 10}]}]},
        TZ,
    )
    assert workout is not None
    assert workout.volume == 500
    assert workout.minutes is None
    stats = compute_stats({"workouts": "bad", "bodyweight": [{"d": 1}]}, NOW, SETTINGS)
    assert stats.total_workouts == 0
    assert stats.body_weight is None
    assert compute_stats(None, NOW, SETTINGS).week_streak == 0


def test_pounds() -> None:
    """lb profiles convert to kg for rewards and comparisons."""
    state = make_state()
    state["unit"] = "lb"
    stats = compute_stats(state, NOW, SETTINGS)
    assert stats.to_kg(1000) == 453.59237


def test_rewards() -> None:
    """Rewards are dated by the workout that crossed the line."""
    stats = compute_stats(make_state(), NOW, SETTINGS)
    earned = {item.reward.id: item.achieved_on for item in evaluate_rewards(stats, SETTINGS)}
    assert earned["workouts_1"] == date(2026, 10, 5)
    assert earned["workouts_10"] == date(2026, 11, 12)
    assert earned["streak_4"] == date(2026, 10, 29)
    assert earned["goal_1"] == date(2026, 10, 23)
    assert earned["records_1"] == date(2026, 10, 19)
    assert earned["volume_1000"] == date(2026, 10, 5)
    assert earned["volume_50000"] == date(2026, 12, 2)
    assert earned["session_2500"] == date(2026, 10, 5)
    assert earned["time_10"] == date(2026, 11, 12)
    assert "session_5000" not in earned
    assert "workouts_25" not in earned

    upcoming = next_rewards(stats, set(earned))
    by_category = {item["category"]: item for item in upcoming}
    assert by_category["workouts"]["id"] == "workouts_25"
    assert by_category["workouts"]["progress"] == 68
    assert by_category["streak"]["id"] == "streak_12"
    assert by_category["volume"]["target"] == 100000


def test_reward_descriptions() -> None:
    """Volume rewards describe themselves with a comparison."""
    assert REWARDS_BY_ID["volume_1000"].describe("kg") == (
        "Lifted 1,000 kg in total, about the weight of a small car."
    )
    assert "lb" in REWARDS_BY_ID["volume_1000"].describe("lb")


def test_comparisons() -> None:
    """Fun comparisons pick a sensible object."""
    assert comparison(975) == "about the weight of a small car"
    assert comparison(8420) == "about the weight of a T. rex"
    assert comparison(30_000) == "as heavy as 2.5 school buses"
    assert comparison(6000) == "about the weight of an African elephant"
    assert comparison(1) is None
    assert comparison(None) is None
    assert format_weight(975, "kg") == "975 kg"
    assert format_weight(80.0, "kg") == "80 kg"
    assert format_weight(250_000, "kg") == "250 t"


def test_builtin_messages() -> None:
    """Built-in messages mention the facts."""
    stats = compute_stats(make_state(), NOW, SETTINGS)
    facts = period_facts(stats, "week", {})
    assert facts["workouts"] == 2
    assert facts["volume"] == 6000
    assert facts["volume_change_pct"] == -33
    text = builtin_message("summary", facts)
    assert "2 workouts" in text
    assert "6,000 kg" in text
    assert "1 more to hit your weekly goal" in text

    text = builtin_message(
        "workout",
        {
            "name": "Push",
            "volume": 975,
            "unit": "kg",
            "comparison": comparison(975),
            "records": ["bench press"],
            "duration_min": 61,
            "sets": 17,
        },
    )
    assert "Push (61 min, 17 sets)" in text
    assert "small car" in text
    assert "bench press" in text


def test_workout_volume_falls_back_to_sets() -> None:
    """Without vol, volume is the sum of weight x reps of done work sets."""
    raw = make_workout(date(2026, 12, 1))
    del raw["vol"]
    workout = parse_workout(raw, TZ)
    assert workout is not None
    assert workout.volume == 80 * 6 * 2 + 20 * 12


def test_signature() -> None:
    """Webhook signatures follow openGym's scheme."""
    secret = "ogwh_secret"
    body = b'{"type":"workout.finished"}'
    now = 1_800_000_000
    sig = hmac.new(secret.encode(), f"{now}.".encode() + body, hashlib.sha256).hexdigest()
    header = f"t={now},v1={sig}"
    assert verify_signature(secret, body, header, now=now)
    assert verify_signature(secret, body, header, now=now + 299)
    assert not verify_signature(secret, body, header, now=now + 301)
    assert not verify_signature("other", body, header, now=now)
    assert not verify_signature(secret, body + b" ", header, now=now)
    assert not verify_signature(secret, body, None, now=now)
    assert not verify_signature(secret, body, f"t={now},v1=zz", now=now)
