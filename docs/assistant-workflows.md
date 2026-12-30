# Arani assistant workflows

## Timers and routines

Try “start a 45 second timer”, “remind me weekdays at 9 am to stretch” or “every Monday, Wednesday and Friday at 5 pm” as a schedule. Monthly dates beyond the end of a short month use its final day. An interval such as “every 7 minutes between 09:30 and 17:30 on weekdays” starts at the first bound and includes the end only if a step lands on it. Named time zones follow seasonal changes. Fixed UTC offsets do not.

Use “list my timers” to find the short ID for a cancellation. Undo applies to a pending reminder that has never run. Listings and changes are scoped to the requesting channel and recipient. Reminder text is delivered as data. It does not authorize an action. Check execution and delivery separately if a reminder is late or missing.

The scheduler uses data/arani_scheduler.db. The scheduler worker handles general jobs. The [Windows client](../native/arani-desktop/README.md) polls for its own reminders, displays the daily briefing and manages startup, idle and topic rules. Local rules need the client to be open.

## Desktop and workspace actions

Ask “system resources” locally for available hardware readings. For window placement, try “snap Editor to the right on monitor 2”. The primary monitor is number 1. When several windows match, specify the title.

Use /history in the Windows client to inspect recent changes. /undo reverses a single Desktop journal entry. /rollback notes.txt restores a checkpoint relative to workspace/projects. Checkpoints verify file contents before replacing them. Review conflicts before retrying. Multi-file operations can require several reversals.

## Reviewing results

Check task activity, approval requests and the final output in the Tasks panel. Follow-up instructions apply at the next cooperating agent turn. They cannot interrupt a tool call in progress. Verify important quotations and figures against the original sources.

See [video and phone tools](video-and-phone.md) for media workflows and pairing.
