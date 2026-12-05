# openGym Tracker for Home Assistant

<img src="custom_components/opengym_tracker/brand/icon@2x.png" alt="openGym Tracker icon" width="120" align="right">

[![hacs][hacs-badge]][hacs-url]
[![Validate][validate-badge]][validate-url]
[![Tests][tests-badge]][tests-url]

Bring your [openGym](https://github.com/DuarteSantos8/openGym) workouts into Home Assistant.
openGym is a self-hosted workout tracker. This integration lets you:

- **Track your training.** See workouts this week and month, weight lifted,
  training time, personal records, body weight and today's planned routine.
- **Keep a streak.** It counts week streaks with freezes, the same rules openGym uses,
  and tracks a weekly goal.
- **Earn rewards.** 39 milestone badges, from *First Rep* to *Megalifter*.
- **Get updates and fun messages.** After every workout and reward you get a
  message like *"This week you lifted 6,000 kg, about the weight of an African
  elephant 🐘"*. Pick an AI Task entity (for example **Google Gemini**) and the AI
  writes them.
- **React instantly.** Optional signed webhooks show a workout as *in progress*
  while you train, and announce it the moment you finish.

> This is a community integration. It is not made by, or affiliated with, the openGym project.

---

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Setup](#setup)
- [Options](#options)
- [Instant updates with webhooks](#instant-updates-with-webhooks)
- [AI messages (Gemini and others)](#ai-messages-gemini-and-others)
- [Entities](#entities)
- [Events](#events)
- [Rewards](#rewards)
- [Action: `opengym_tracker.generate_message`](#action-opengym_trackergenerate_message)
- [Blueprints](#blueprints)
- [Automation examples](#automation-examples)
- [Dashboard example](#dashboard-example)
- [How the numbers are worked out](#how-the-numbers-are-worked-out)
- [Privacy](#privacy)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Publishing to the HACS default store](#publishing-to-the-hacs-default-store)

## Requirements

- Home Assistant **2025.8** or newer.
- An openGym server with **API tokens** (Settings → Integrations → API tokens). They
  exist in openGym 1.4.x, and this integration was written against 1.4.6.
- Home Assistant must be able to reach the openGym server, on your network or on the internet.
- *Optional:* webhooks need the server setting `INTEGRATIONS=webhook`. See
  [Instant updates with webhooks](#instant-updates-with-webhooks).
- *Optional:* an AI Task entity for AI-written messages, for example from the
  Google Gemini integration.

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open this repository in HACS.][my-hacs-badge]][my-hacs-url]

1. Open **HACS** in Home Assistant.
2. Open the menu (⋮) → **Custom repositories**. Add `https://github.com/izikavi/opengym_ha`
   with type **Integration**. The button above does this for you.
3. Search for **openGym Tracker** and select **Download**.
4. Restart Home Assistant.

### Manual

Copy `custom_components/opengym_tracker` into the `custom_components` folder of your Home
Assistant configuration directory, then restart Home Assistant.

## Setup

### 1. Create an API token in openGym

1. Open openGym → **Settings → Integrations → API tokens** → create a token.
2. Name it, for example *Home Assistant*.
3. Set **Workouts** to **See** (view). Set **Body weight** to **See** too if you want the
   body weight sensor. Leave everything else off: the integration only reads.
4. For **Expiry** choose **Until revoked**. If you pick a shorter expiry, Home Assistant
   asks you for a new token when it runs out.
5. Copy the token. It starts with `ogt_` and is shown only once.

### 2. Add the integration

[![Open your Home Assistant instance and start setting up openGym Tracker.][my-config-badge]][my-config-url]

**Settings → Devices & services → Add integration → openGym Tracker**, then enter:

| Field | Example |
| --- | --- |
| openGym address | `https://gym.example.com` or `http://192.168.1.20:8080` (the address you open openGym at) |
| API token | `ogt_…` |
| Verify SSL certificate | Turn off only for self-signed certificates |

Each openGym profile becomes one device, named *openGym &lt;profile name&gt;*. To add
another profile (a partner, a family member), add the integration again with that
profile's token.

## Options

**Settings → Devices & services → openGym Tracker → Configure** has three pages:

**Goals and streak**

| Option | Default | Meaning |
| --- | --- | --- |
| Weekly goal | 3 | Workouts per week you aim for. Drives *Weekly goal progress*, *Weekly goal met* and the goal rewards. |
| First day of the week | Monday | Monday, Sunday or Saturday, as in openGym. |
| Streak freezes | Generous (2) | Like openGym: every 4 weeks of training earn a freeze (up to 0, 1 or 2). A missed week spends a freeze instead of breaking the streak. |
| Only weeks that hit the goal count | Off | Off: any week with a workout counts, as in openGym. On: a week must hit your weekly goal. |
| Check openGym every | 5 min | Each check is one small request. The full profile is only downloaded when something changed. |

**Messages and AI**: see [AI messages](#ai-messages-gemini-and-others).

**Instant updates (webhooks)**: see the next section.

## Instant updates with webhooks

Without webhooks, everything still works. Updates just arrive with the next check,
within a few minutes. Webhooks add:

- `binary_sensor.…_workout_in_progress`, which turns on when you start a workout
  (good for a gym playlist or "do not disturb").
- Instant workout, PR and weigh-in events.
- Real exercise names in PR events. Without webhooks, built-in exercises appear as
  `exercise 0025`, because the openGym API only stores their ids.

Setup:

1. On the openGym **server**, set `INTEGRATIONS=webhook`. If Home Assistant is on your
   home network (for example `http://192.168.x.x:8123`), also set `INTEGRATIONS_ALLOW_LAN=1`.
   openGym blocks private addresses by default.
2. In Home Assistant open **openGym Tracker → Configure → Instant updates (webhooks)**.
   The page shows your webhook address, for example
   `http://192.168.1.10:8123/api/webhook/<long id>`.
3. In openGym open **Settings → Integrations → Add webhook**, paste that address, tick all
   events (*Workout started*, *Workout finished*, *New personal record*, *Weigh-in logged*)
   and save.
4. openGym shows a **signing secret** once. Paste it into the Home Assistant page and submit.
5. Press **Test** in openGym. The diagnostic sensor *Last webhook* (disabled by default,
   enable it under the device) shows `… (test)`.

Every delivery is checked against the signing secret: HMAC-SHA256, at most 5 minutes old.
Deliveries with a wrong signature are refused with `401`. Clearing the secret turns webhooks off.

## AI messages (Gemini and others)

The integration writes a short message:

- after every new workout (with rewards unlocked in that workout),
- when you unlock a reward on its own,
- whenever you call the [`generate_message`](#action-opengym_trackergenerate_message) action,
  for example in a weekly recap.

Messages land in `sensor.…_coach_message`, the `event.…_message` entity and the
`opengym_tracker_message` event. The ready-made [blueprint](#blueprints) sends them to your phone.

**Without AI**, messages are built in and use fun comparisons:

> 💪 Great session! Push (61 min, 17 sets). You moved 8,420 kg, about the weight of a T. rex. 🏆 New PR: barbell bench press! 🔥 Week streak: 9.

**With AI** (any Home Assistant *AI Task* entity: Google Gemini, OpenAI, Anthropic, Ollama…):

1. Set up the AI integration, for example **Google Gemini**, so that it has an AI Task entity
   such as `ai_task.google_ai_task`.
2. Open **openGym Tracker → Configure → Messages and AI** and pick that entity.
3. Optionally set a personality, for example *"a grumpy drill sergeant"* or *"my overly
   proud grandmother"*.

The AI gets only the numbers (workout name, duration, sets, weight lifted, PR exercise
names, streak, goal, a suggested comparison) and is told not to invent any. If the AI
fails or times out, the built-in message is used instead. The language follows your
Home Assistant language.

## Entities

Entity ids start with the device name, for example `sensor.opengym_izik_week_streak`.

### Sensors

| Sensor | State | Useful attributes |
| --- | --- | --- |
| Workouts this week | count | `goal`, `remaining`, `last_week`, `week_start` |
| Weekly goal progress | % | `goal`, `done` |
| Workouts this month | count | |
| Total workouts | count | |
| Lifted this week | kg / lb | `comparison` (*"about the weight of a horse"*), `last_week`, `change_vs_last_week_pct` |
| Lifted this month | kg / lb | `comparison` |
| Total lifted | kg / lb | `comparison` |
| Training time this week | minutes | |
| Total training time | hours | |
| Week streak | weeks | `best`, `freezes_available`, `this_week_counts`, `recent_weeks` |
| Best week streak | weeks | |
| Personal records this week | count | `records` (exercise, date, workout) |
| Total personal records | count | |
| Last workout | timestamp | `name`, `date`, `duration_min`, `volume`, `sets`, `reps`, `records`, `comparison` |
| Body weight | kg / lb | `date`, `change_7d`, `change_30d` |
| Today's plan | routine name, `Rest` or unknown | `routine_id` |
| Rewards earned | count | `rewards`: earned badges, newest first |
| Latest reward | title | `description`, `icon`, `achieved_on` |
| Next reward | title of the closest reward | `progress` (%), `current`, `target`, `all` (next reward in each category) |
| Coach message | latest message (first 255 characters) | `message` (full text), `kind`, `source` (`ai` or `builtin`), `generated_at` |
| Last webhook *(diagnostic, disabled)* | timestamp | `event` |

Weekly and monthly totals restart from zero each week or month, so Home Assistant's
statistics and history graphs handle them correctly. Weight sensors follow the kg/lb
setting of your openGym profile.

### Binary sensors

| Binary sensor | On when |
| --- | --- |
| Trained today | a workout is logged today |
| Weekly goal met | this week's workouts ≥ weekly goal |
| Workout in progress | a workout started and has not finished, from webhooks (cleared after 6 hours) |

### Event entities

| Event entity | Event types |
| --- | --- |
| Workout | `started`, `finished` |
| Personal record | `personal_record` |
| Weigh-in | `weigh_in` |
| Reward | `earned` |
| Message | `workout`, `reward` |

## Events

The integration also fires these on the event bus. Every event includes `config_entry_id`
and `profile`.

| Event | When | Data |
| --- | --- | --- |
| `opengym_tracker_workout_started` | a workout starts (webhooks only) | `workout_id`, `name`, `started_at`, `routine`, `exercises` |
| `opengym_tracker_workout_finished` | a new workout appears | `workout_id`, `name`, `date`, `duration_min`, `sets`, `reps`, `exercises`, `volume`, `unit`, `records`, `comparison`, `week_streak`, `workouts_this_week`, `weekly_goal`, `volume_this_week`, `volume_this_week_comparison` |
| `opengym_tracker_personal_record` | a workout has new PRs | `workout_id`, `workout_name`, `date`, `unit`, `records` (with `weight`/`reps` from webhooks), `exercises` |
| `opengym_tracker_weigh_in` | a new or changed weigh-in | `date`, `weight`, `unit`, `change_7d`, `change_30d` |
| `opengym_tracker_reward` | a reward is unlocked | `id`, `title`, `description`, `category`, `icon`, `achieved_on` |
| `opengym_tracker_message` | a message was written after a workout or reward | `kind` (`workout`/`reward`), `message`, `source` |

Only activity from the last 48 hours is announced. When you first set up the integration,
or type in old workouts later, they are counted but not announced. Old milestones are
recorded silently, so your phone does not get dozens of notifications on day one.

## Rewards

openGym shows its own badges in the app, but its API does not expose them. So the
integration keeps its own catalog, worked out from your full history. Each reward is dated
by the workout that earned it.

| Category | Rewards |
| --- | --- |
| Workouts | First Rep (1) · Warmed Up (10) · Regular (25) · Half Century (50) · Centurion (100) · Iron Habit (250) · Gym Legend (500) · Thousand Club (1,000) |
| Week streak | On Fire (4) · Quarter Strong (12) · Half-Year Hero (26) · Year of Iron (52) · Unstoppable (104), the same week counts as openGym's streak badges |
| Weekly goal | Goal Getter (1 week) · Consistent (4) · Dedicated (12) · Committed (26) · Goal Machine (52) |
| Personal records | Personal Best (1) · Record Breaker (10) · PR Machine (25) · Limit Pusher (50) · Record Collector (100) |
| Total lifted | First Tonne (1 t, a small car 🚗) · Ten Tonnes (🐘) · Fifty Tonnes (🚌) · Whale Lifter (100 t, a blue whale 🐋) · Jumbo Jet (250 t ✈️) · Space Station (500 t 🛰️) · Megalifter (1,000 t) |
| Biggest session | Big Session (2.5 t) · Heavy Day (5 t 🦏) · Ten-Tonne Session (10 t 🐘) · Beast Mode (20 t 🦖) |
| Training time | Ten Hours · Fifty Hours · Hundred Hours · Iron Lungs (250 h) · Five Hundred Hours |

Weight thresholds are in kilograms. Profiles that use pounds see them converted.

## Action: `opengym_tracker.generate_message`

Writes a recap, with AI if configured. It updates the *Coach message* sensor and can return
the text, so you can send it anywhere.

| Field | Default | Values |
| --- | --- | --- |
| `period` | `week` | `last_workout`, `today`, `week`, `last_week`, `month`, `all_time` |
| `use_ai` | `true` | `false` forces the built-in message |
| `extra_instructions` | | Free text for the AI, for example *"Mention that tomorrow is leg day."* |
| `config_entry_id` | | Only needed with more than one openGym profile |

```yaml
action: opengym_tracker.generate_message
data:
  period: week
response_variable: recap
# recap.message -> "📊 This week you did 3 workouts and lifted 9,750 kg, about the
#                   weight of a T. rex. ..."
# recap.facts   -> the numbers behind it
```

## Blueprints

| Blueprint | What it does | Import |
| --- | --- | --- |
| Send coach messages to my phone | Sends each workout and reward message to your phone | [![Import][bp-badge]][bp-notify] |
| Weekly recap | A weekly summary with a fun comparison, on the days and time you choose | [![Import][bp-badge]][bp-recap] |
| Workout reminder | Reminds you to train if nothing is logged by a set time, skipping rest days | [![Import][bp-badge]][bp-reminder] |

The blueprints are in [`blueprints/automation/opengym_tracker`](blueprints/automation/opengym_tracker).

## Automation examples

**Celebrate a personal record with the lights**

```yaml
triggers:
  - trigger: event
    event_type: opengym_tracker_personal_record
actions:
  - action: light.turn_on
    target:
      entity_id: light.living_room
    data:
      color_name: gold
      flash: long
  - action: notify.mobile_app_my_phone
    data:
      title: "New PR 🏆"
      message: "{{ trigger.event.data.exercises | join(', ') }}"
```

**Gym playlist while working out** (needs webhooks)

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.opengym_izik_workout_in_progress
    to: "on"
actions:
  - action: media_player.play_media
    target:
      entity_id: media_player.gym_speaker
    data:
      media_content_id: "spotify:playlist:YOUR_PLAYLIST"
      media_content_type: playlist
```

**"You've earned your screen time"** (a home reward for hitting the weekly goal)

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.opengym_izik_weekly_goal_met
    to: "on"
actions:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.gaming_unlocked
  - action: notify.mobile_app_my_phone
    data:
      message: >-
        Weekly goal smashed ✅ — {{ states('sensor.opengym_izik_lifted_this_week') | int }} kg,
        {{ state_attr('sensor.opengym_izik_lifted_this_week', 'comparison') }}. Gaming unlocked 🎮
```

## Dashboard example

```yaml
type: vertical-stack
cards:
  - type: markdown
    content: >-
      ### {{ states('sensor.opengym_izik_coach_message') }}

      🔥 **{{ states('sensor.opengym_izik_week_streak') }}-week streak**
      (best {{ state_attr('sensor.opengym_izik_week_streak', 'best') }},
      ❄️ {{ state_attr('sensor.opengym_izik_week_streak', 'freezes_available') }} freezes)

      This week: **{{ states('sensor.opengym_izik_lifted_this_week') | int }} kg**,
      {{ state_attr('sensor.opengym_izik_lifted_this_week', 'comparison') or 'nothing lifted yet' }}

      Next reward: **{{ states('sensor.opengym_izik_next_reward') }}**
      ({{ state_attr('sensor.opengym_izik_next_reward', 'progress') }}%)
  - type: gauge
    entity: sensor.opengym_izik_weekly_goal_progress
    name: Weekly goal
  - type: entities
    entities:
      - sensor.opengym_izik_today_s_plan
      - sensor.opengym_izik_last_workout
      - sensor.opengym_izik_workouts_this_month
      - sensor.opengym_izik_total_lifted
      - sensor.opengym_izik_body_weight
      - sensor.opengym_izik_latest_reward
```

Check the exact entity ids under **Settings → Devices & services → openGym Tracker**, because they
depend on your profile name.

## How the numbers are worked out

- The integration reads your profile with a **read-only API token**
  (`GET /api/token/data`). It only downloads it again when the revision changes
  (`GET /api/token/data/rev`), well within openGym's 120 reads per minute.
- **Volume** ("lifted") is openGym's own per-workout volume (weight × reps). If a workout
  has none, it adds up the finished work sets, skipping warm-ups.
- **Streak** follows openGym's published rules: a week with a workout counts; every 4
  counted weeks earn a freeze; a missed week spends one. The current week never breaks the
  streak while it is still running. The app can also excuse a missed week with a "sick" or
  "travelling" day note. Notes are not read by this integration, so in that rare case the
  numbers can differ from the app.
- **Today's plan** uses the one-off plan for today if there is one, otherwise the weekly plan.
  openGym's floating *rotation* weeks are not shown.
- **Comparisons** use rough, well-known weights: a house cat 4.5 kg, a horse 500 kg, a
  small car 1 t, an African elephant 6 t, a T. rex 8 t, a school bus 12 t, a blue whale
  100 t, the Eiffel Tower 7,300 t.

## Privacy

- The API token is stored in Home Assistant's config entry and only sent to your openGym
  server. It is redacted from diagnostics.
- With an AI Task entity selected, the numbers in a message go to that AI provider: workout
  name, duration, sets, weight lifted, PR exercise names, streak, goal and body weight in
  recaps. Workout notes are never sent. Without an AI entity nothing leaves your network
  except the calls to openGym.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| *"The API token was refused"* / a repair asks to re-authenticate | The token expired or was revoked. Create a new one (expiry *Until revoked*) and enter it in the repair dialog. |
| *"The API token cannot read workouts"* | Edit the token in openGym and set Workouts to *See*. |
| Body weight sensor is unknown | Give the token *See* access to Body weight, or log a weigh-in. |
| Webhook test never arrives | The server needs `INTEGRATIONS=webhook`, plus `INTEGRATIONS_ALLOW_LAN=1` for a home-network Home Assistant. `.local` names usually do not resolve inside the openGym container, so use an IP address. |
| Log says *"Rejected an openGym webhook"* | Paste the signing secret again, and check both machines' clocks: signatures older than 5 minutes are refused. |
| PR events show `exercise 0025` | Built-in exercise names are not in the openGym API. Turn on webhooks and the integration learns the names. |

Diagnostics: **Settings → Devices & services → openGym Tracker → ⋮ → Download diagnostics**
(counts only, secrets redacted).

## Development

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest
```

The pure logic (stats, streaks, rewards, comparisons) is in `stats.py`, `rewards.py`
and `fun.py`, with no Home Assistant imports, so it is easy to test.

## Publishing to the HACS default store

Anyone can already install this as a HACS **custom repository**. To get it listed in
the HACS default store:

1. Make the GitHub repository public and add a **description** and **topics**, for example
   `home-assistant`, `hacs`, `homeassistant-integration`, `opengym`, `fitness`.
2. Make sure the **Validate** workflow (hassfest + HACS action) and **Tests** pass on the
   default branch.
3. Create a **GitHub release** (for example `v1.0.0`, matching `version` in
   `manifest.json`). HACS offers releases as versions.
4. Brand images live in `custom_components/opengym_tracker/brand/`, which Home Assistant
   2026.3+ shows without a pull request to `home-assistant/brands`.
5. Open a pull request to [`hacs/default`](https://github.com/hacs/default) adding
   `izikavi/opengym_ha` to the `integration` list.

## License

[MIT](LICENSE). openGym itself is AGPL-3.0 and is not included here. This integration
only talks to its HTTP API.

[hacs-badge]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg
[hacs-url]: https://hacs.xyz
[validate-badge]: https://github.com/izikavi/opengym_ha/actions/workflows/validate.yml/badge.svg
[validate-url]: https://github.com/izikavi/opengym_ha/actions/workflows/validate.yml
[tests-badge]: https://github.com/izikavi/opengym_ha/actions/workflows/tests.yml/badge.svg
[tests-url]: https://github.com/izikavi/opengym_ha/actions/workflows/tests.yml
[my-hacs-badge]: https://my.home-assistant.io/badges/hacs_repository.svg
[my-hacs-url]: https://my.home-assistant.io/redirect/hacs_repository/?owner=izikavi&repository=opengym_ha&category=integration
[my-config-badge]: https://my.home-assistant.io/badges/config_flow_start.svg
[my-config-url]: https://my.home-assistant.io/redirect/config_flow_start/?domain=opengym_tracker
[bp-badge]: https://my.home-assistant.io/badges/blueprint_import.svg
[bp-notify]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fizikavi%2Fopengym_ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fopengym_tracker%2Fnotify_messages.yaml
[bp-recap]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fizikavi%2Fopengym_ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fopengym_tracker%2Fweekly_recap.yaml
[bp-reminder]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fizikavi%2Fopengym_ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fopengym_tracker%2Fworkout_reminder.yaml
