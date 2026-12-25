"""Preview work against supplied availability. All timestamps include an offset."""

from datetime import datetime, timedelta, timezone
from graphlib import TopologicalSorter


def _instant(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("Times must include a UTC offset.")
    return instant.astimezone(timezone.utc)


def _ranges(pairs):
    merged = []
    for start, end in sorted((_instant(a), _instant(b)) for a, b in pairs):
        if start >= end:
            raise ValueError("Each time range must end after it starts.")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def preview_work_capacity(tasks: list, windows: list, busy: list | None = None,
                          delay_minutes: int = 0) -> dict:
    """Simulate a single worker. Delay consumes available working minutes."""
    if type(delay_minutes) is not int or delay_minutes < 0:
        raise ValueError("Delay must be a nonnegative whole number of minutes.")
    if not isinstance(tasks, list) or len(tasks) > 200 or not all(isinstance(t, dict) for t in tasks):
        raise ValueError("Provide a list of up to 200 task objects.")
    free = _ranges(windows)
    for start, end in _ranges(busy or []):
        remaining = []
        for a, b in free:
            if a < start:
                remaining.append((a, min(b, start)))
            if end < b:
                remaining.append((max(a, end), b))
        free = remaining

    durations, deadlines, dependencies = {}, {}, {}
    for task in tasks:
        name = task.get("id")
        minutes = task.get("minutes")
        parents = task.get("depends_on", [])
        if not isinstance(name, str) or not name.strip() or name in durations:
            raise ValueError("Each task needs a unique nonempty string ID.")
        if type(minutes) is not int or minutes <= 0:
            raise ValueError(f"Provide a positive whole-minute estimate for {name}.")
        if not isinstance(parents, list) or not all(isinstance(x, str) for x in parents):
            raise ValueError("depends_on must be a list of task IDs.")
        durations[name] = timedelta(minutes=minutes)
        deadlines[name] = _instant(task["deadline"]) if task.get("deadline") else datetime.max.replace(tzinfo=timezone.utc)
        dependencies[name] = set(parents)
    for name, parents in dependencies.items():
        missing = parents - durations.keys()
        if missing:
            raise ValueError(f"Unknown dependencies for {name}: {sorted(missing)}")

    # Prioritize prerequisites of urgent work, even when they have no due date.
    priority = deadlines.copy()
    for name in reversed(list(TopologicalSorter(dependencies).static_order())):
        for parent in dependencies[name]:
            priority[parent] = min(priority[parent], priority[name])
    order, done = [], set()
    while len(order) < len(tasks):
        ready = (key for key in durations if key not in done and dependencies[key] <= done)
        chosen = min(ready, key=priority.get)
        order.append(chosen)
        done.add(chosen)

    def simulate(delay):
        slots = iter(free)
        cursor = end = None
        blocks, late, unfinished = [], [], []
        for name, duration in [(None, timedelta(minutes=delay)), *((k, durations[k]) for k in order)]:
            while duration:
                if cursor == end:
                    cursor, end = next(slots, (None, None))
                    if cursor is None:
                        if name is not None:
                            unfinished.append(name)
                        break
                used = min(end - cursor, duration)
                if name is not None:
                    blocks.append({"id": name, "start": cursor.isoformat(), "end": (cursor + used).isoformat()})
                duration -= used
                cursor += used
            if name is not None and not duration and cursor > deadlines[name]:
                late.append(name)
        return {"blocks": blocks, "late": late, "unfinished": unfinished}

    baseline = simulate(0)
    forecast = simulate(delay_minutes) if delay_minutes else baseline
    prior = set(baseline["late"] + baseline["unfinished"])
    return {"available_minutes": sum((b-a).total_seconds() for a, b in free) / 60,
            "baseline": baseline, "forecast": forecast,
            "newly_at_risk": [k for k in forecast["late"] + forecast["unfinished"] if k not in prior]}
