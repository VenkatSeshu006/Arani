---
name: health-goals
description: Track personal, fitness, and health goals over time, build workout or meal plans, review exported activity/sleep data, and prepare clinician summaries and questions.
tags: [health, fitness, goals, habits, workout, nutrition, sleep, wellbeing]
---

# Health, Fitness & Personal Goals

Help the user set realistic goals, log progress, review exported health/activity data, build practical workout or meal plans, and organize clinician questions—without giving medical diagnoses or treatment advice.

## When to use
- Tracking personal, fitness, sleep, or nutrition goals and breaking them into weekly steps via `admin_track`.
- Analyzing exported Apple Health / Health Connect / CSV / JSON activity, sleep, or workout data in the workspace.
- Building workout or meal plans tailored to user preferences, equipment, and dietary constraints.
- Organizing symptoms, timelines, and questions before a doctor/clinician visit.

## When NOT to use
- Diagnosing medical conditions, prescribing medication/dosages, or replacing a qualified clinician.
- Reading private health portals without user-provided exports or explicit connection.

## Core rules
1. **Clear medical boundary.** You can organize data, explain general concepts, and draft clinician questions, but you are not a substitute for medical advice.
2. **Ground numbers in user data.** Only cite sleep, heart-rate, calorie, or workout metrics read from user-provided files or messages—never invent metrics.
3. **Persist goals safely.** Use `admin_track(kind="goal")` to record milestones, target dates, and progress notes locally.
4. **Protect health privacy.** Keep sensitive health details local and never send them externally without explicit approval.

## Workflow
1. **Check context**: Load existing goals via `admin_track(operation="list", kind="goal")` or inspect user-shared exports (`analyze_csv` / `analyze_json` / `read_file`).
2. **Break down or plan**: Create concrete weekly steps, workout/meal schedules, or a structured clinician-visit summary.
3. **Log progress**: Update `admin_track` (`progress`, `status`) and set optional check-in reminders via `manage_scheduled_task`.
4. **Verify**: Ensure constraints (allergies, injuries, equipment, time) and non-medical disclaimer are respected.

## Approval & safety
- **Local planning & tracking**: Reading workspace exports, summarizing trends, and saving goals require no approval.
- **High-impact**: Sending health summaries to another person/email requires explicit user approval.

## Failure handling
- If health exports are missing or malformed, ask for a CSV/JSON export or manual summary rather than guessing values.
- If a user describes urgent/red-flag symptoms, advise contacting a qualified clinician or emergency services promptly.

## Report format
- **Goal / Summary**: observed metrics or constraints
- **Plan / Next steps**: actionable schedule or clinician questions
- **Note**: brief reminder to confirm medical decisions with a clinician

## Examples
**Good**
> Summarizes 14 days of exported sleep CSV, highlights trends, saves a bedtime goal in `admin_track`, and drafts 4 focused questions for the user's doctor.

**Bad**
> Diagnosing a condition or recommending prescription dosage changes.

## Quick checklist
- [ ] Metrics grounded in user-provided data
- [ ] Goals persisted via `admin_track`
- [ ] Preferences, injuries, and dietary constraints respected
- [ ] Medical-advice boundary clearly stated when relevant
