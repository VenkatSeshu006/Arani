"""Run simple spreadsheet handoffs through the existing specialists without model drafting."""
import math
import re
from pathlib import Path


def workbook_registry(request, hub, progress, cancel):
    match = re.fullmatch(
        r"(?:(?:please|can you|could you) )?(?:analy[sz]e|read|use) "
        r"((?:[\w-]+/)*[\w-]+\.(?:xlsx|csv)),? (?:and |then )?(?:create|make|prepare|generate) "
        r"(?:a |the )?(?:report|slides|presentation|deck)"
        r"(?: and (?:a |the )?(?:report|slides|presentation|deck))?[.!?]?",
        request.strip(), re.I)
    if not match:
        return None
    from agents.bootstrap import create_execution_registry
    from core.pi_runtime import PiAgentRuntime
    config = dict(hub.config)
    workspace = dict(config.get("workspace") or {})
    workspace["root"] = str(workspace.get("root") or hub.arani_root / "workspace" / "projects")
    config["workspace"] = workspace
    runtime = PiAgentRuntime(config=config, arani_root=hub.arani_root,
                             approval_callback=hub.approval_callback,
                             progress_callback=progress, cancel_event=cancel)
    return create_execution_registry(scoped_agent_factory=lambda tools, options:
                                     WorkbookRunner(match[1], runtime, tools))


def summarize(data):
    sheets = data.get("sheets", [data])
    if len(sheets) != 1:
        raise ValueError("Select a single sheet for the summary.")
    sheet = sheets[0]
    if any(sheet.get(k) for k in ("truncated", "columns_truncated", "malformed_rows")):
        raise ValueError("Incomplete input. Check the file before generating reports.")
    columns = sheet.get("columns") if "sheets" in data else sheet["column_summary"]
    metrics = []
    for name, col in columns.items():
        if not col.get("numeric"):
            continue
        if not name.strip() or len(name) > 55 or col.get("missing"):
            raise ValueError("Check missing values or long column labels.")
        values = [float(col["numeric"][k]) for k in ("min", "average", "max")]
        if not all(math.isfinite(v) for v in values):
            raise ValueError("Non-finite value in spreadsheet.")
        metrics.append((name, values))
    if not 1 <= len(metrics) <= 12:
        raise ValueError("Use a table with 1 to 12 numeric columns.")
    return {"rows": sheet["row_count"], "metrics": metrics}


class WorkbookRunner:
    def __init__(self, source, runtime, allowed):
        self.source, self.runtime, self.allowed = source, runtime, allowed
        self.last_tool_results = []
        self.last_task_status = "needs_review"

    def call(self, tool, **args):
        if tool not in self.allowed:
            raise PermissionError(tool)
        result = self.runtime.execute(tool, args)
        self.last_tool_results.append({"tool": tool, "status": "success", "result": result})
        return result

    def run(self, task, context):
        try:
            if context["action"] == "analyze_data":
                tool = "analyze_csv" if self.source.lower().endswith(".csv") else "analyze_xlsx"
                result = summarize(self.call(tool, relative_path=self.source))
            elif context["action"] == "write" and self.runtime.approval_callback:
                prior = next(s for s in context["execution_results"] if s["action"] == "analyze_data")
                result = self.write(prior["output"]["result"], context["expected_outputs"])
            else:
                return "This delivery requires an approval callback."
        except (ValueError, RuntimeError, OSError, StopIteration, KeyError) as exc:
            return str(exc)
        self.last_task_status = "completed"
        return result

    def write(self, summary, expected):
        stem = Path(self.source).stem
        title = stem.replace("_", " ").replace("-", " ").title() + " summary"
        note = f"Source: {self.source} ({summary['rows']} data rows)"
        lines = [note]
        if self.source.lower().endswith(".xlsx"):
            lines.append("Based on stored cell values. Formulas were not recalculated.")
        slides = [{"title": title, "bullets": lines.copy()}]
        for name, values in summary["metrics"]:
            low, mean, high = values
            line = f"{name} averaged {mean:.8g}, ranging from {low:.8g} to {high:.8g}."
            lines.append(line)
            slides.append({"title": f"{name} averaged {mean:.8g}",
                           "chart": {"categories": ["Minimum", "Average", "Maximum"],
                                     "series": {name: values}}})
        base = self.source.rsplit(".", 1)[0] + "_summary"
        if expected == ["Report"]:
            path = base + ".docx"
            self.call("create_docx_document", relative_path=path, title=title, paragraphs=lines)
            text = self.call("extract_docx_text", relative_path=path)["text"]
            if not all(line in text for line in lines):
                raise ValueError("Report readback failed.")
        elif expected == ["Presentation"]:
            path = base + ".pptx"
            self.call("create_pptx_presentation", relative_path=path, slides=slides)
            info = self.call("extract_pptx_text", relative_path=path)
            if info["slide_count"] != len(slides):
                raise ValueError("Slide count mismatch.")
            from pptx import Presentation
            from tools.filesystem import AraniFilesystem
            fs = AraniFilesystem(self.runtime.config["workspace"]["root"])
            saved = Presentation(fs._resolve(path))
            charts = [shape.chart for slide in saved.slides for shape in slide.shapes if shape.has_chart]
            if len(charts) != len(summary["metrics"]):
                raise ValueError("Unexpected number of charts.")
            for chart, (label, values) in zip(charts, summary["metrics"]):
                series = chart.series[0]
                if series.name != label or len(series.values) != len(values) or not all(
                    math.isclose(a, b) for a, b in zip(series.values, values)
                ):
                    raise ValueError("Chart values do not match the spreadsheet.")
        else:
            raise ValueError("Unexpected deliverable.")
        return f"Created and checked {path}"
