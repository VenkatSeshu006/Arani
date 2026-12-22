from core.router import AraniRouter


def test_group_files_skips_inference():
    router = AraniRouter.__new__(AraniRouter)
    router.llm = None
    assert router.classify("Group the files in downloads by extension.")["feature"] == "files"


def test_router_routes_tool_based_research_to_task():
    class FakeLLM:
        def __init__(self):
            self.system_prompt = ""

        def generate(self, **kwargs):
            self.system_prompt = kwargs["system_prompt"]
            return '{"intent":"TASK","reason":"Needs current web research."}'

    llm = FakeLLM()
    router = AraniRouter.__new__(AraniRouter)
    router.llm = llm

    fast_result = router.classify("Search the web for current API changes")
    assert fast_result["intent"] == "TASK"
    assert fast_result["feature"] == "web_research"

    llm_result = router.classify("Investigate current API changes")
    assert llm_result["intent"] == "TASK"
    assert "current web research" in llm.system_prompt


def test_router_fast_paths_conversational_search_requests():
    router = AraniRouter.__new__(AraniRouter)
    router.llm = None

    for q in (
        "hey can you search for delimitation bill",
        "search for amazons new llm that has around 1 trillion parameters",
    ):
        res = router.classify(q)
        assert res["intent"] == "TASK"
        assert res["feature"] == "web_research"

    # Workspace/codebase searches must not be hijacked by fast web_research
    assert _is_not_web_research(router, "search codebase for router")
    deep_res = router.classify("research Amazon's trillion-parameter model in detail")
    assert deep_res["intent"] == "TASK"
    assert deep_res["feature"] == "web_research_deep"


def _is_not_web_research(router, query: str) -> bool:
    class FakeLLM:
        def generate(self, **kwargs):
            return '{"intent":"TASK","reason":"Workspace search."}'

    router.llm = FakeLLM()
    return router.classify(query).get("feature") != "web_research"


def test_router_keeps_stable_conceptual_questions_separate_from_actions():
    class FakeLLM:
        def generate(self, **kwargs):
            return '{"intent":"QUESTION","reason":"Stable explanation."}'

    router = AraniRouter.__new__(AraniRouter)
    router.llm = FakeLLM()

    assert router.classify("How does a hash table work?")["intent"] == "QUESTION"


def test_router_sends_stored_scheduler_queries_to_tools():
    class FakeLLM:
        def generate(self, **kwargs):
            return '{"intent":"TASK","reason":"Needs the saved scheduler state."}'

    router = AraniRouter.__new__(AraniRouter)
    router.llm = FakeLLM()

    assert router.classify("What scheduled tasks do I have?")["intent"] == "TASK"


def test_router_fast_paths_greetings_without_calling_llm():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for greetings")

    router = AraniRouter(llm=BoomLLM())
    for phrase in ("hi", "Hello!", "good morning", "Thanks!"):
        res = router.classify(phrase)
        assert res["intent"] == "CHAT"


def test_router_parses_wrapped_json_from_llm_response():
    class WrappedLLM:
        def generate(self, **kwargs):
            return 'Sure! Here is the JSON:\n{"intent": "TASK", "reason": "Needs workspace search"}\n'

    router = AraniRouter(llm=WrappedLLM())
    assert router.classify("Can you inspect all functions here?")["intent"] == "TASK"


def test_router_routes_workspace_and_coding_prompts_to_task():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for clear workspace/coding TASK prompts")

    router = AraniRouter(llm=BoomLLM())
    prompts = [
        "Create a python script hello.py in the workspace that prints Arani OK and run it",
        "i want you to create hello.py file and wirte any random python code in it",
        "list the projects we have in our workspace",
        "can you tell what we in our calculator project for workspace",
        "what's inside that calculator.py",
        "okay, can you add another function into that which allows to find the power of number, i mean 2 power is 8 or something like this.",
        r"C:\AI-Lab\Arani\workspace\projects list files from here",
    ]
    for prompt in prompts:
        res = router.classify(prompt)
        assert res["intent"] == "TASK", f"Expected TASK for {prompt!r}, got {res}"


def test_router_fallback_routes_action_and_file_prompts_to_task():
    class GarbageLLM:
        def generate(self, **kwargs):
            return "not valid json at all"

    router = AraniRouter(llm=GarbageLLM())
    assert router.classify("Check main.py please")["intent"] == "TASK"
    assert router.classify("What is Python?")["intent"] == "QUESTION"


def test_router_routes_natural_language_ppt_requests_to_task():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for clear PPT generation prompts")

    router = AraniRouter(llm=BoomLLM())
    for prompt in (
        "hey, i have a presentation tomorrow i need a ppt about quantum computing, can you make on for me",
        "okay give me a ppt with that contetnt",
        "i meant to create a ppt for me with that content",
    ):
        res = router.classify(prompt)
        assert res["intent"] == "TASK"
        assert res.get("feature") == "document_generation"

    assert router.classify("What is a ppt?")["intent"] == "QUESTION"


def test_router_routes_memory_recall_questions_to_question():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for memory recall questions")

    router = AraniRouter(llm=BoomLLM())
    for prompt in (
        "do you remember that we have created a ppt",
        "Did we create a presentation earlier?",
        "Have we worked on calculator.py?",
    ):
        assert router.classify(prompt)["intent"] == "QUESTION"
