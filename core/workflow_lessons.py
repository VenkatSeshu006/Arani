"""Privacy-bounded, regression-gated workflow lessons."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid


WORKFLOW_LESSONS = {
    "artifact-readback": (
        "After creating a document or other artifact, read the saved artifact back "
        "and verify that it contains the requested subject-specific information."
    ),
    "code-test-evidence": (
        "After code changes, run the smallest relevant tests or diagnostics and "
        "report the observed result rather than relying on an agent's success claim."
    ),
    "research-source-grounding": (
        "For factual research, support material claims with inspected sources and "
        "state when reliable evidence is unavailable."
    ),
    "data-validation": (
        "For data transformations, validate the produced values against the input "
        "and the requested criteria before reporting completion."
    ),
}

ACTION_TO_LESSON = {
    "write": "artifact-readback",
    "writer": "artifact-readback",
    "implementation": "code-test-evidence",
    "test": "code-test-evidence",
    "research": "research-source-grounding",
    "analyze_data": "data-validation",
}


class WorkflowLessonStore:
    """Track only generic evaluator-derived lesson categories, never task text."""

    def __init__(self, database_path: str | Path, project_root: str | Path | None = None):
        self.database_path = Path(database_path)
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parents[1]
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_lesson_candidates (
                    category TEXT PRIMARY KEY,
                    observations INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'candidate',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_lesson_observations (
                    outcome_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    PRIMARY KEY (outcome_id, category),
                    FOREIGN KEY (category) REFERENCES workflow_lesson_candidates(category)
                )
                """
            )

    def observe_report(self, report: object) -> list[str]:
        if not isinstance(report, dict):
            return []
        verification = report.get("verification")
        records = verification.get("records", []) if isinstance(verification, dict) else []
        if not isinstance(records, list):
            return []

        categories: set[str] = set()
        for record in records:
            if not isinstance(record, dict) or record.get("status") not in {"failed", "needs_review"}:
                continue
            checks = record.get("checks")
            if isinstance(checks, dict) and checks.get("explicit_validation") is True:
                continue
            action = str(record.get("action", "")).strip().lower()
            category = ACTION_TO_LESSON.get(action)
            if category:
                categories.add(category)

        self._record_categories(categories)
        return sorted(categories)

    def record_explicit_correction(
        self,
        category: str,
        *,
        explicitly_generalized: bool = False,
    ) -> list[str]:
        if not explicitly_generalized:
            raise PermissionError(
                "A correction can become a cross-task candidate only when the user explicitly marks it as general."
            )
        if category not in WORKFLOW_LESSONS:
            raise ValueError(f"Unknown workflow lesson category: {category}")
        self._record_categories({category})
        return [category]

    def _record_categories(self, categories: set[str]) -> None:
        if not categories:
            return
        outcome_id = str(uuid.uuid4())
        with sqlite3.connect(self.database_path) as connection:
            for category in sorted(categories):
                connection.execute(
                    """
                    INSERT INTO workflow_lesson_candidates (category)
                    VALUES (?)
                    ON CONFLICT(category) DO NOTHING
                    """,
                    (category,),
                )
                inserted = connection.execute(
                    """
                    INSERT OR IGNORE INTO workflow_lesson_observations (outcome_id, category)
                    VALUES (?, ?)
                    """,
                    (outcome_id, category),
                ).rowcount
                if inserted:
                    connection.execute(
                        """
                        UPDATE workflow_lesson_candidates
                        SET observations = observations + 1, updated_at = CURRENT_TIMESTAMP
                        WHERE category = ?
                        """,
                        (category,),
                    )

    def list_candidates(self) -> list[dict[str, object]]:
        with sqlite3.connect(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT category, observations, status, updated_at
                FROM workflow_lesson_candidates ORDER BY category
                """
            ).fetchall()
        return [
            {
                "category": row[0],
                "observations": row[1],
                "status": row[2],
                "lesson": WORKFLOW_LESSONS[row[0]],
                "updated_at": row[3],
            }
            for row in rows
        ]

    def promote(self, category: str, *, approved: bool = False) -> dict[str, object]:
        if not approved:
            raise PermissionError("Promoting a workflow lesson requires explicit user approval.")
        if category not in WORKFLOW_LESSONS:
            raise ValueError(f"Unknown workflow lesson category: {category}")
        with sqlite3.connect(self.database_path) as connection:
            row = connection.execute(
                "SELECT observations FROM workflow_lesson_candidates WHERE category = ?",
                (category,),
            ).fetchone()
        if row is None or row[0] < 2:
            raise ValueError("A lesson needs evaluator-confirmed outcomes from at least two tasks before promotion.")

        self._run_regression_suite()
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                """
                UPDATE workflow_lesson_candidates
                SET status = 'promoted', updated_at = CURRENT_TIMESTAMP
                WHERE category = ?
                """,
                (category,),
            )
        return {"category": category, "status": "promoted", "lesson": WORKFLOW_LESSONS[category]}

    def remove(self, category: str, *, approved: bool = False) -> bool:
        if not approved:
            raise PermissionError("Removing a workflow lesson requires explicit user approval.")
        if category not in WORKFLOW_LESSONS:
            raise ValueError(f"Unknown workflow lesson category: {category}")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("DELETE FROM workflow_lesson_observations WHERE category = ?", (category,))
            cursor = connection.execute(
                "DELETE FROM workflow_lesson_candidates WHERE category = ?",
                (category,),
            )
        return cursor.rowcount > 0

    def guidance(self) -> str:
        with sqlite3.connect(self.database_path) as connection:
            rows = connection.execute(
                "SELECT category FROM workflow_lesson_candidates WHERE status = 'promoted' ORDER BY category"
            ).fetchall()
        return "\n".join(f"- {WORKFLOW_LESSONS[row[0]]}" for row in rows)

    def _run_regression_suite(self) -> None:
        test_file = self.project_root / "tests" / "test_workflow_lessons.py"
        if not test_file.is_file():
            raise FileNotFoundError(f"Workflow lesson regression suite is missing: {test_file}")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(test_file)],
            cwd=self.project_root,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            details = (result.stdout + "\n" + result.stderr).strip()[-2000:]
            raise RuntimeError(f"Workflow lesson regression suite failed:\n{details}")
