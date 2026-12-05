"""Constants for the openGym Tracker integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "opengym_tracker"
MANUFACTURER: Final = "openGym"

# Config entry data
CONF_WEBHOOK_ID: Final = "webhook_id"

# Options
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_WEEKLY_GOAL: Final = "weekly_goal"
CONF_WEEK_START: Final = "week_start"
CONF_STREAK_FREEZES: Final = "streak_freezes"
CONF_STREAK_REQUIRES_GOAL: Final = "streak_requires_goal"
CONF_AI_TASK_ENTITY: Final = "ai_task_entity"
CONF_AI_PERSONA: Final = "ai_persona"
CONF_AUTO_MESSAGES: Final = "auto_messages"
CONF_WEBHOOK_SECRET: Final = "webhook_secret"

DEFAULT_SCAN_INTERVAL: Final = 5  # minutes
DEFAULT_WEEKLY_GOAL: Final = 3
DEFAULT_WEEK_START: Final = "monday"
DEFAULT_STREAK_FREEZES: Final = 2
DEFAULT_AI_PERSONA: Final = "an upbeat, witty personal trainer who loves fun comparisons"

WEEK_STARTS: Final = {"monday": 0, "saturday": 5, "sunday": 6}

# Events fired on the Home Assistant event bus
EVENT_WORKOUT_STARTED: Final = f"{DOMAIN}_workout_started"
EVENT_WORKOUT_FINISHED: Final = f"{DOMAIN}_workout_finished"
EVENT_PERSONAL_RECORD: Final = f"{DOMAIN}_personal_record"
EVENT_WEIGH_IN: Final = f"{DOMAIN}_weigh_in"
EVENT_REWARD: Final = f"{DOMAIN}_reward"
EVENT_MESSAGE: Final = f"{DOMAIN}_message"

# openGym webhook event types
WEBHOOK_WORKOUT_STARTED: Final = "workout.started"
WEBHOOK_WORKOUT_FINISHED: Final = "workout.finished"
WEBHOOK_WORKOUT_PR: Final = "workout.pr"
WEBHOOK_WEIGHIN: Final = "weighin.logged"

# Only announce things that happened recently, so importing history or the
# first sync never floods automations with old events.
ANNOUNCE_WINDOW_HOURS: Final = 48
# A workout that started but never finished is considered abandoned after this.
WORKOUT_IN_PROGRESS_TIMEOUT_HOURS: Final = 6

KG_PER_LB: Final = 0.45359237

STORAGE_VERSION: Final = 1

SERVICE_GENERATE_MESSAGE: Final = "generate_message"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_PERIOD: Final = "period"
ATTR_USE_AI: Final = "use_ai"
ATTR_EXTRA_INSTRUCTIONS: Final = "extra_instructions"
PERIODS: Final = ("last_workout", "today", "week", "last_week", "month", "all_time")
