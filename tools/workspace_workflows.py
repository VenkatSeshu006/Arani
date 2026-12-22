"""Local file workflows. No shell commands or external notification channels."""
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import time

from core.scheduler.engine import RetryableTaskError
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore


def cpu_percent():
    """Sample machine-wide CPU utilization without requiring a background service."""
    if os.name == "nt":
        import ctypes

        def sample():
            idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
            if not ctypes.windll.kernel32.GetSystemTimes(
                    ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                raise OSError("Unable to sample CPU utilization")
            return idle.value, kernel.value + user.value
    else:
        def sample():
            fields = Path("/proc/stat").read_text().splitlines()[0].split()
            ticks = list(map(int, fields[1:9]))
            return ticks[3] + ticks[4], sum(ticks)

    idle, total = sample()
    time.sleep(0.25)
    idle_after, total_after = sample()
    if total_after <= total:
        raise OSError("No CPU sample available")
    return 100 * (1 - (idle_after - idle) / (total_after - total))


def execute_check(fs, metadata, *, now=None, sample_cpu=cpu_percent):
    """Called by the scheduler on every interval, with workspace containment rechecked."""
    kind = metadata["mechanical_kind"]
    target = metadata["target"]
    if kind == "conditional_scan":
        hour = (now or datetime.now().astimezone()).hour
        start, end = metadata["hours"]
        if not start <= hour < end:
            return {"status": "skipped", "reason": "outside time window"}
        if not sample_cpu() < metadata["cpu_below"]:
            return {"status": "skipped", "reason": "CPU threshold"}
    try:
        text = fs.read_bytes(target, max_bytes=fs.MAX_TEXT_BYTES).decode("utf-8")
    except OSError as exc:
        raise RetryableTaskError(f"Cannot read {target}: {exc}") from exc
    issues = [i for i, line in enumerate(text.splitlines(), 1)
              if re.search(r"\b(?:error|failed|fatal)\b", line, re.I)]
    result = {"status": "processed", "target": target, "lines": len(text.splitlines()), "issues": issues}
    if issues and kind == "monitor":
        digest = hashlib.sha256((target + "\0" + text).encode()).hexdigest()
        alert = f"workflow-alerts/{digest}.json"
        path = fs._resolve(alert)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(result, stream)
            result["alert"] = alert
        except FileExistsError:
            result["already_reported"] = True
    return result


def parse_workflow(text):
    """Only fully specified local actions may bypass planning."""
    target = r"([a-zA-Z0-9_./-]+)"
    text = text.strip().removesuffix(".")
    match = re.fullmatch(r"(?:create (?:a )?workflow:?\s*)?monitor " + target +
                         r" for errors and (?:send|write) local alerts", text, re.I)
    if match:
        return {"kind": "monitor", "target": match[1]}
    match = re.fullmatch(r"(?:set up task:\s*)?scan " + target +
                         r" for errors only if CPU < (\d+)% and time is (\d+)-(\d+) (AM|PM)", text, re.I)
    if match:
        start, end = int(match[3]), int(match[4])
        if not 1 <= start <= 12 or not 1 <= end <= 12:
            raise ValueError("Use a 12-hour local time window")
        offset = 12 if match[5].upper() == "PM" else 0
        return {"kind": "conditional_scan", "target": match[1], "cpu_below": int(match[2]),
                "start": start % 12 + offset, "end": end % 12 + offset}
    match = re.fullmatch(r"(?:create (?:a )?workflow:\s*)?scan " + target +
                         r" for errors and retry up to (\d+) times with exponential backoff", text, re.I)
    if match:
        return {"kind": "retry_scan", "target": match[1], "retries": int(match[2])}
    match = re.fullmatch(r"process (\d+) (?:text )?files in " + target +
                         r": convert (?:TXT|text) to JSON, validate, (?:then )?move originals to archive if successful",
                         text, re.I)
    if match:
        return {"folder": match[2], "expected_count": int(match[1])}


class WorkspaceWorkflows:
    def __init__(self, fs, database):
        self.fs = fs
        self.database = database

    def schedule(self, kind: str, target: str, cpu_below: int = 0, start: int = 0,
                 end: int = 0, retries: int = 0):
        if kind not in {"monitor", "conditional_scan", "retry_scan"}:
            raise ValueError("Unknown workflow")
        path = self.fs._resolve(target)
        if not path.is_file() and kind != "retry_scan":
            raise ValueError("A workspace text file is required")
        if not 0 <= retries <= 10:
            raise ValueError("Expected 0 to 10 retries")
        metadata = {"execution_mode": "mechanical", "mechanical_kind": kind, "target": target}
        if kind == "conditional_scan":
            if not (0 < cpu_below <= 100 and 0 <= start < end <= 24):
                raise ValueError("Invalid CPU threshold or local time window")
            metadata.update(cpu_below=cpu_below, hours=[start, end])
        recurring = kind != "retry_scan"
        job = ScheduledJob(
            name=f"{kind} {target}", task=f"Scan {target} for errors",
            schedule_type="interval" if recurring else "once",
            interval_seconds=60 if recurring else None, max_attempts=retries + 1,
            run_at=(datetime.now().astimezone() + timedelta(seconds=5)).isoformat(),
            metadata=metadata,
        )
        job.next_run = job.run_at
        store = SchedulerStore(self.database)
        store.save_job(job)
        saved = store.get_job(job.job_id)
        return {"job_id": saved.job_id, "kind": kind, "target": target,
                "interval_seconds": saved.interval_seconds, "max_attempts": saved.max_attempts,
                "next_run": saved.next_run}

    def archive_text(self, folder: str, expected_count: int, cancel_event=None):
        """Preserve the original until a round trip succeeds. Never replace archived data."""
        base = self.fs._resolve(folder)
        if not base.is_dir() or base == self.fs.workspace_root or not 1 <= expected_count <= 1000:
            raise ValueError("Expected a named workspace folder and a batch of 1 to 1000 files")
        inputs = sorted(base.glob("*.txt"))
        if len(inputs) != expected_count:
            raise ValueError(f"Expected {expected_count} text files, found {len(inputs)}")
        done, errors = [], {}
        for source in inputs:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Cancelled")
            try:
                if source.is_symlink() or not source.is_file() or source.stat().st_size > self.fs.MAX_TEXT_BYTES:
                    raise ValueError("Not a bounded regular file")
                original = source.read_bytes()
                payload = {"text": original.decode("utf-8")}
                output = self.fs._resolve(f"{folder}/converted/{source.stem}.json")
                archive = self.fs._resolve(f"{folder}/archive/{source.name}")
                if output.parent != base / "converted" or archive.parent != base / "archive":
                    raise ValueError("Invalid batch output directory")
                for path in (output, archive):
                    path.parent.mkdir(exist_ok=True)
                if archive.exists():
                    raise FileExistsError(archive.name)
                if not output.exists():
                    with output.open("x", encoding="utf-8") as stream:
                        json.dump(payload, stream, ensure_ascii=False)
                if json.loads(output.read_text(encoding="utf-8")) != payload or source.read_bytes() != original:
                    raise ValueError("Validation failed")
                # Exclusive creation avoids a race with another writer.
                with archive.open("xb") as stream:
                    stream.write(original)
                if archive.read_bytes() != original or source.read_bytes() != original:
                    raise ValueError("Archive verification failed")
                source.unlink()
                done.append(source.name)
            except (OSError, ValueError) as exc:
                errors[source.name] = str(exc)
        return {"processed": len(done), "errors": errors, "folder": folder}
