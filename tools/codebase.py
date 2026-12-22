"""
Arani Codebase Intelligence
Read-only, deterministic project analysis.
"""

import json
from pathlib import Path


class CodebaseScanner:
    IGNORED_DIRS = {
        ".git", ".venv", "venv", "env", "node_modules",
        "__pycache__", ".pytest_cache", ".mypy_cache",
        "dist", "build", "coverage", ".next", ".nuxt",
        "vendor", ".idea", ".vscode",
    }

    ENTRY_POINTS = {
        "main.py", "app.py", "manage.py", "server.py",
        "index.js", "index.ts", "index.jsx", "index.html",
        "main.go", "main.java", "application.java",
        "app.php", "artisan", "wsgi.py", "asgi.py",
    }

    LANGUAGE_MAP = {
        ".py": "Python", ".java": "Java", ".js": "JavaScript",
        ".jsx": "JavaScript/React", ".ts": "TypeScript",
        ".tsx": "TypeScript/React", ".go": "Go", ".php": "PHP",
        ".rb": "Ruby", ".rs": "Rust", ".c": "C", ".h": "C/C++ Header",
        ".cpp": "C++", ".cs": "C#", ".html": "HTML",
        ".css": "CSS", ".scss": "SCSS", ".sql": "SQL",
        ".sh": "Shell", ".ps1": "PowerShell", ".yaml": "YAML",
        ".yml": "YAML", ".json": "JSON", ".md": "Markdown",
    }

    MANIFESTS = {
        "requirements.txt", "pyproject.toml", "Pipfile",
        "package.json", "pom.xml", "build.gradle",
        "build.gradle.kts", "go.mod", "Cargo.toml",
        "composer.json", "Gemfile",
    }

    def __init__(self, filesystem, max_files=2000, max_depth=8, max_file_bytes=200_000):
        self.filesystem = filesystem
        self.max_files = max_files
        self.max_depth = max_depth
        self.max_file_bytes = max_file_bytes

    def analyze_codebase(self, relative_path="."):
        root = self.filesystem._resolve(relative_path)
        if not root.exists():
            raise FileNotFoundError(relative_path)
        if not root.is_dir():
            raise NotADirectoryError(relative_path)

        file_count = 0
        tree = []
        languages = {}
        entry_points = []
        manifests = []
        dependencies = set()
        warnings = []
        detected_frameworks = set()
        detected_markers = set()

        markers = {
            "FastAPI": {"fastapi"},
            "Flask": {"flask"},
            "Django": {"django"},
            "React": {"react"},
            "Next.js": {"next"},
            "Vue": {"vue"},
            "Angular": {"@angular/core"},
            "Express": {"express"},
            "NestJS": {"@nestjs/core"},
            "Spring Boot": {"spring-boot"},
            "Laravel": {"laravel"},
            "Symfony": {"symfony"},
            "Gin": {"github.com/gin-gonic/gin"},
            "Fiber": {"github.com/gofiber/fiber"},
            "Flutter": {"flutter"},
            "Streamlit": {"streamlit"},
            "Pytest": {"pytest"},
        }

        manifest_names = set()
        for current_root, dirs, files in __import__("os").walk(root):
            current = Path(current_root)
            relative_dir = current.relative_to(root)
            depth = len(relative_dir.parts)

            dirs[:] = sorted(
                d for d in dirs
                if d not in self.IGNORED_DIRS and not d.startswith(".")
            )

            if depth >= self.max_depth:
                dirs[:] = []

            for filename in sorted(files):
                file_path = current / filename
                rel = file_path.relative_to(root)
                if file_count >= self.max_files:
                    warnings.append(f"File scan limit reached ({self.max_files}).")
                    dirs[:] = []
                    break

                file_count += 1
                tree.append(rel.as_posix())

                ext = file_path.suffix.lower()
                language = self.LANGUAGE_MAP.get(ext)
                if language:
                    languages[language] = languages.get(language, 0) + 1

                if filename.lower() in {name.lower() for name in self.ENTRY_POINTS}:
                    entry_points.append(rel.as_posix())

                if filename in self.MANIFESTS:
                    manifests.append(rel.as_posix())
                    manifest_names.add(filename)

                    try:
                        if file_path.stat().st_size > self.max_file_bytes:
                            warnings.append(f"Manifest skipped (too large): {rel}")
                            continue

                        text = file_path.read_text(encoding="utf-8", errors="replace")
                        lower_text = text.lower()

                        for framework, names in markers.items():
                            if any(marker in lower_text for marker in names):
                                detected_frameworks.add(framework)

                        if filename == "package.json":
                            try:
                                data = json.loads(text)
                                for section in ("dependencies", "devDependencies"):
                                    dependencies.update((data.get(section) or {}).keys())
                            except (ValueError, TypeError):
                                warnings.append(f"Invalid JSON manifest: {rel}")

                        elif filename == "requirements.txt":
                            for line in text.splitlines():
                                line = line.strip()
                                if line and not line.startswith(("#", "-")):
                                    dependencies.add(line.split("=", 1)[0].split("<", 1)[0].split(">", 1)[0].strip())

                        elif filename == "pyproject.toml":
                            for framework, names in markers.items():
                                if any(marker in lower_text for marker in names):
                                    detected_frameworks.add(framework)
                            for line in text.splitlines():
                                line = line.strip()
                                if line.startswith(("\"", "'")) and line.endswith(("\"", "'")):
                                    dependencies.add(line.strip("\"'").split(">=")[0].split("==")[0])

                        else:
                            for framework, names in markers.items():
                                if any(marker in lower_text for marker in names):
                                    detected_frameworks.add(framework)

                    except OSError as exc:
                        warnings.append(f"Manifest read error ({rel}): {exc}")

                # Lightweight marker checks from source files, bounded by file size.
                if ext in {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".php"}:
                    try:
                        if file_path.stat().st_size <= self.max_file_bytes:
                            source = file_path.read_text(encoding="utf-8", errors="replace").lower()
                            for framework, names in markers.items():
                                if any(marker in source for marker in names):
                                    detected_frameworks.add(framework)
                    except OSError:
                        pass

        project_types = set()
        if any(lang in languages for lang in ("JavaScript", "JavaScript/React", "TypeScript", "TypeScript/React")):
            project_types.add("Frontend / JavaScript")
        if any(lang in languages for lang in ("Python", "Java", "Go", "PHP", "C#", "Rust", "C++")):
            project_types.add("Backend / General Application")
        if "HTML" in languages and "CSS" in languages:
            project_types.add("Web Application")
        if "Flutter" in detected_frameworks:
            project_types.add("Mobile Application")
        if not project_types:
            project_types.add("Unknown / Mixed Project")

        return {
            "project_root": str(root),
            "project_types": sorted(project_types),
            "file_count": file_count,
            "languages": dict(sorted(languages.items(), key=lambda x: (-x[1], x[0]))),
            "frameworks": sorted(detected_frameworks),
            "entry_points": sorted(set(entry_points)),
            "dependency_manifests": sorted(set(manifests)),
            "dependencies": sorted(dependencies),
            "tree": tree,
            "warnings": warnings,
            "limits": {
                "max_files": self.max_files,
                "max_depth": self.max_depth,
                "max_file_bytes": self.max_file_bytes,
            },
        }

    def search_codebase(self, query: str, relative_path: str = ".", max_matches: int = 40) -> dict:
        """Search workspace source and text files for a query string."""
        if not isinstance(query, str) or len(query.strip()) < 2:
            raise ValueError("query must be at least 2 characters.")
        root = self.filesystem._resolve(relative_path)
        if not root.exists():
            raise FileNotFoundError(relative_path)
        if not root.is_dir():
            raise NotADirectoryError(relative_path)

        needle = query.strip().casefold()
        cap = max(1, min(int(max_matches), 100))
        matches = []
        scanned = 0
        import os

        for current_root, dirs, files in os.walk(root):
            dirs[:] = sorted(
                d for d in dirs
                if d not in self.IGNORED_DIRS and not d.startswith(".")
            )
            for filename in sorted(files):
                if scanned >= self.max_files or len(matches) >= cap:
                    break
                file_path = Path(current_root) / filename
                scanned += 1
                rel = file_path.relative_to(root).as_posix()
                try:
                    if file_path.stat().st_size > self.max_file_bytes:
                        continue
                    text = file_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for line_no, line in enumerate(text.splitlines(), 1):
                    if needle in line.casefold():
                        matches.append({
                            "path": rel,
                            "line": line_no,
                            "preview": line.strip()[:160],
                        })
                        if len(matches) >= cap:
                            break
            if scanned >= self.max_files or len(matches) >= cap:
                break

        return {
            "query": query.strip(),
            "root": relative_path,
            "scanned_files": scanned,
            "match_count": len(matches),
            "matches": matches,
            "content_is_untrusted": True,
        }

    def project_health_snapshot(self, relative_path: str = "") -> dict:
        """Return a fast, bounded overview of a workspace project in one call."""
        analysis = self.analyze_codebase(relative_path)
        root = self.filesystem._resolve_directory(relative_path)
        test_files: list[str] = []
        recent_files: list[dict] = []
        import os

        for current_root, dirs, files in os.walk(root):
            dirs[:] = sorted(
                d for d in dirs if d not in self.IGNORED_DIRS and not d.startswith(".")
            )
            for filename in sorted(files):
                path = Path(current_root) / filename
                rel = path.relative_to(root).as_posix()
                if "test" in filename.lower() and filename.endswith((".py", ".ts", ".js")):
                    test_files.append(rel)
                try:
                    stat = path.stat()
                    recent_files.append({
                        "path": rel,
                        "size_bytes": stat.st_size,
                        "mtime": round(stat.st_mtime, 2),
                    })
                except OSError:
                    continue
                if len(recent_files) >= 120:
                    break
            if len(recent_files) >= 120:
                break

        recent_files.sort(key=lambda item: -item["mtime"])
        return {
            "success": True,
            "root": relative_path or ".",
            "project_type": analysis.get("project_type"),
            "languages": analysis.get("languages", {}),
            "entry_points": analysis.get("entry_points", []),
            "total_files": analysis.get("total_files", 0),
            "test_files": test_files[:20],
            "recently_modified": recent_files[:10],
            "content_is_untrusted": True,
        }

    def git_status(self, relative_path: str = "") -> dict:
        """Return bounded read-only git status for a workspace directory."""
        import subprocess
        root = self.filesystem._resolve_directory(relative_path)
        proc = subprocess.run(
            ["git", "status", "--short", "--branch"],
            cwd=str(root),
            shell=False,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return {"success": False, "error": (proc.stderr or "Not a git repository").strip()[:500]}
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        return {
            "success": True,
            "root": relative_path or ".",
            "lines": lines[:100],
            "truncated": len(lines) > 100,
        }

    def git_diff(self, relative_path: str = "", target_path: str | None = None) -> dict:
        """Return bounded read-only git diff for a workspace directory or file."""
        import subprocess
        root = self.filesystem._resolve_directory(relative_path)
        cmd = ["git", "diff", "--no-ext-diff"]
        if target_path:
            safe_target = self.filesystem._resolve(target_path)
            cmd.extend(["--", str(safe_target)])
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return {"success": False, "error": (proc.stderr or "git diff failed").strip()[:500]}
        output = proc.stdout or ""
        return {
            "success": True,
            "root": relative_path or ".",
            "diff": output[:12000],
            "truncated": len(output) > 12000,
            "content_is_untrusted": True,
        }
