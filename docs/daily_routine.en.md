# Daily routine

Blueprint: [`blueprints/automation/daily_routine.yaml`](../blueprints/automation/daily_routine.yaml) · [Tests](testing.md#daily-routine-scenarios)

One automation per routine (brush teeth, take a pill, water the plants),
created from a form: no YAML. The routine is an item of a to-do list. It is
reminded on your phones while it is not ticked, and goes back to "to do"
every night. Tracking issue: [#22](https://github.com/mtx26/ha-blueprints/issues/22).

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fdaily_routine.yaml)

## Requirements

- Home Assistant 2026.12 or later.
- A to-do list, for example a [Local To-do](https://www.home-assistant.io/integrations/local_todo/) list:
  [![Add Local To-do](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=local_todo).
  Several routines can share one list.
- The Companion app on every phone to remind.
- For a reminder after the wake-up time: a timestamp sensor holding today's
  wake-up time (a sleep tracker, a template sensor…). A "next alarm" sensor
  does not fit: it moves to the next alarm as soon as the alarm rings.

## Configuration

**Settings › Automations & scenes › Create automation › Create from
blueprint › Daily routine**, one automation per routine.
Home Assistant names them all "Daily routine": give each one its own name when
you save it.

| Section | Input | Default | Meaning |
|---|---|---|---|
| Routine | Routine name | (required) | Also the item's name in the list: case and surrounding spaces are ignored. The item is created when missing. |
| | To-do list | (required) | The list holding the item. |
| Reminder | Remind | At a fixed time | Or some minutes after the wake-up time. |
| | Fixed time | 08:00 | Fixed time mode. |
| | Wake-up time sensor | (none) | Wake-up mode: timestamp sensor. |
| | Minutes after the wake-up time | 30 | Wake-up mode, 0 to 720. |
| | Not after | 23:59 | No reminder from this time on, the same day. |
| | Days | every day | Days with a reminder. The item is reset every day anyway. |
| | Only when this person is home | (always) | No reminder while the person is away. |
| | Only when these conditions hold | (always) | Any Home Assistant conditions, for example a night mode or a vacation switch. No reminder while one is false. |
| Notification | Phones (Companion app) | (required) | One or more phones. |
| | Title | the routine name | |
| | Message | It's time. | Templates allowed. |
| | Button label | Done | The button that ticks the routine. |
| | Group | routine | Notifications of a group are stacked together on the phone. |

## Behaviour

- **Reminder**: at the fixed time, or at the first minute after the wake-up
  time plus the delay, the phones are notified when all of these hold:
  today is one of the days, it is before the end time, the person is home
  (if one is chosen), the extra conditions hold and the item is not ticked.
  Nothing is sent later the same day, even if the person comes home.
- **Notification**: the standard Companion app format, sent to
  `notify.mobile_app_<phone>`:

  ```yaml
  title: Brush teeth
  message: It's time.
  data:
    tag: routine_brush_teeth          # a new reminder replaces the old one
    group: routine
    actions:
      - action: ROUTINE_DONE_brush_teeth_2026-12-22
        title: Done
  ```

- **Done**: the button ticks the item, only if the date it carries is
  today: a notification left from yesterday ticks nothing. Ticking the item
  on any to-do card or tablet works too. Either way, the reminder disappears
  from every phone chosen.
- **Midnight**: at 00:00 a ticked item goes back to "to do".
- **Restart**: when Home Assistant starts, the automation catches up once
  what it missed while stopped: the midnight reset, then a reminder of today
  whose time has passed, before the end time, if the automation did not run
  since that time. A second restart sends nothing more.
- No night rule: if notifications must stay silent at night, a notification
  relay or the phone's own settings handle it.

## Limits

- The wake-up mode is checked every minute: the reminder comes up to one
  minute after the wake-up time plus the delay.
- When the wake-up sensor changes during the day to a time already passed,
  the reminder comes right away, again if the item is not ticked.
- A phone without a notify action (Companion app with no push) stops the
  sends to the phones after it in the list.
- The catch-up relies on the automation's last run, kept by Home Assistant
  across restarts; a new automation that never ran resets nothing on start.
- Two routines whose names give the same slug (`Brush teeth` and
  `brush-teeth`) share the button and the tag: give them distinct names.
