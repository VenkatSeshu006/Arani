"""Tests for PiAgentRuntime reliability: parsing, lane scoping, invalid args, truncation, and directory read."""

from __future__ import annotations

from core.pi_runtime import PiAgentRuntime
from tools.registry import ToolRegistry


def test_parse_tool_call_formats_and_malformed():
    # JSON form
    assert PiAgentRuntime._parse_tool_call('{"action": "read_file", "arguments": {"relative_path": "a.txt"}}') == (
        "read_file",
        {"relative_path": "a.txt"},
    )
    # XML <tool_call><function=...> form
    xml = "<tool_call>\n<function=write_file>\n<parameter=relative_path>\nx.txt\n</parameter>\n<parameter=content>\nhi\n</parameter>\n</function>\n</tool_call>"
    assert PiAgentRuntime._parse_tool_call(xml) == ("write_file", {"relative_path": "x.txt", "content": "hi"})
    # Comment + JSON inside <tool_call>
    commented = '<tool_call>\n# read_file\n{"path": "_bench/file_002/sales.csv"}\n</tool_call>'
    assert PiAgentRuntime._parse_tool_call(commented) == ("read_file", {"path": "_bench/file_002/sales.csv"})
    # Fenced JSON array with name/parameters
    fenced = '```json\n[{"name": "analyze_csv", "parameters": {"relative_path": "a.csv"}}]\n```'
    assert PiAgentRuntime._parse_tool_call(fenced) == ("analyze_csv", {"relative_path": "a.csv"})
    # Malformed / plain text
    assert PiAgentRuntime._parse_tool_call("{bad json") is None
    assert PiAgentRuntime._parse_tool_call("<tool_call>broken</tool_call>") is None
    assert PiAgentRuntime._parse_tool_call("Final answer text.") is None


def test_files_lane_scoping_and_tool_list_formatting(tmp_path):
    reg = ToolRegistry()
    reg.register("list_files", "List workspace files " + "x" * 150, lambda relative_path="": [])
    reg.register("read_file", "Read a file", lambda relative_path: "")
    reg.register("web_search", "Search the web", lambda query: {})
    reg.register("desktop_click", "Click UI", lambda x, y: {})

    class _LLM:
        def __init__(self):
            self.sys_prompts = []
            self.tool_names = []

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.2):
            self.sys_prompts.append(system_prompt)
            self.tool_names.append([t["name"] for t in (tools or [])])
            return "Done."

    llm = _LLM()
    rt = PiAgentRuntime(llm=llm, arani_root=tmp_path, registry=reg)
    res = rt.run("In _bench/file_003, find the largest file")
    assert res["status"] == "completed"
    assert set(llm.tool_names[0]) == {"list_files", "read_file"}
    assert "web_search" not in llm.tool_names[0]
    assert "desktop_click" not in llm.tool_names[0]
    # One-line tool format with max 120-char description
    tool_line = [l for l in llm.sys_prompts[0].splitlines() if l.startswith("list_files(")][0]
    assert "list_files(relative_path?) - " in tool_line
    assert len(tool_line.split(" - ", 1)[1]) <= 120


def test_invalid_args_observation_truncation_and_directory_error(tmp_path):
    reg = ToolRegistry()
    reg.register("safe_write_file", "Write file", lambda relative_path, content="": "ok")

    def _read_file(relative_path: str) -> str:
        if relative_path == "folder":
            raise ValueError(f"'{relative_path}' is a directory; use list_files")
        return "A" * 7000

    reg.register("read_file", "Read file", _read_file)
    reg.register("list_files", "List files", lambda relative_path="": [])

    class _SeqLLM:
        def __init__(self):
            self.calls = []

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.2):
            self.calls.append(messages[-1]["content"])
            step = len(self.calls)
            if step == 1:
                return '{"action": "safe_write_file", "arguments": {"bad_key": "x"}}'
            if step == 2:
                return '{"action": "read_file", "arguments": {"relative_path": "folder"}}'
            if step == 3:
                return '{"action": "read_file", "arguments": {"relative_path": "big.txt"}}'
            return "All checked."

    llm = _SeqLLM()
    rt = PiAgentRuntime(llm=llm, arani_root=tmp_path, registry=reg)
    res = rt.run("Read folder and big.txt")
    assert res["status"] == "completed"
    assert "Invalid arguments for safe_write_file. Expected: relative_path, content?. Got: bad_key." in llm.calls[1]
    assert "folder is a directory; use list_files" in llm.calls[2]
    assert "chars omitted]..." in llm.calls[3]
    assert len(llm.calls[3]) <= 6100


def test_arg_coercion_and_repeat_failure_guard(tmp_path):
    reg = ToolRegistry()

    def _pick(relative_path: str, top_n: int = 3, recursive: bool = True, mapping: dict | None = None):
        return {"relative_path": relative_path, "top_n": top_n, "recursive": recursive, "mapping": mapping}

    reg.register("pick", "Pick top n", _pick)
    out = reg.execute("pick", {"path": "box", "top_n": "5", "recursive": "false", "mapping": '{"a":[".py"]}'})
    assert out == {"relative_path": "box", "top_n": 5, "recursive": False, "mapping": {"a": [".py"]}}

    reg2 = ToolRegistry()
    reg2.register("fail_tool", "Always fails", lambda relative_path: (_ for _ in ()).throw(RuntimeError("boom")))

    class _LoopLLM:
        def chat(self, *, messages, system_prompt, tools=None, temperature=0.2):
            return '{"action": "fail_tool", "arguments": {"relative_path": "x"}}'

    res = PiAgentRuntime(llm=_LoopLLM(), arani_root=tmp_path, registry=reg2).run("Run fail_tool")
    assert res["status"] == "incomplete"
    assert "4 failed tool calls" in res["answer"]
    assert res["tool_calls"][1]["status"] == "repeat_blocked"


def test_mutation_task_refuses_done_without_mutating_tool(tmp_path):
    reg = ToolRegistry()
    reg.register("list_files", "List files", lambda relative_path="": ["a.py"])
    reg.register("organize_by_extension", "Sort files", lambda relative_path, mapping: {"moved": []})

    class _NoMutateLLM:
        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            assert temperature == 0.0
            return "All files are organized!"

    res = PiAgentRuntime(llm=_NoMutateLLM(), arani_root=tmp_path, registry=reg).run(
        "In _bench/file_004/inbox, sort the files into subfolders"
    )
    assert res["status"] == "incomplete"
    assert "no file was changed" in res["answer"]
