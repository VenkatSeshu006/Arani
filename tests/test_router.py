from core.router import AraniRouter


def test_instruction_takes_priority_over_examples_and_constraints():
    from core.pi_runtime import PiAgentRuntime
    from core.workflow_evidence import user_authorized_plugin_operations, user_authorized_scheduler_operations

    router = AraniRouter()
    for prompt in (
        "Write a Python script that prints 'remind me tomorrow'",
        "Fix the bug in router.py that breaks the phrase 'create a plugin'",
        'Write a Python script that prints "remind me tomorrow"',
        "Fix the test in router.py for ‘create a plugin’",
        "Don't search the web, just review the latest changes in my repo",
        "Please don’t browse the internet; inspect this repo",
    ):
        route = router.match_rules(prompt)
        assert (route["intent"], route["feature"]) == ("TASK", "coding"), prompt
        assert PiAgentRuntime.classify_lane(prompt) == "code", prompt
        assert not user_authorized_plugin_operations(prompt)
        assert not user_authorized_scheduler_operations(prompt)

    assert router.match_rules("What is the difference between a daily reminder and a timer?")["intent"] == "QUESTION"
    reminder = "Remind me tomorrow to 'create a plugin'"
    assert router.match_rules(reminder)["feature"] == "scheduler"
    assert user_authorized_scheduler_operations(reminder) == {"create"}
    assert not user_authorized_plugin_operations(reminder)
    plugin = "Create a plugin called 'remind me tomorrow'"
    assert router.match_rules(plugin)["feature"] == "plugins"
    assert user_authorized_plugin_operations(plugin) == {"create"}
    assert not user_authorized_scheduler_operations(plugin)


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


def test_router_keeps_self_context_in_chat_and_preserves_real_tasks():
    class GarbageLLM:
        def generate(self, **kwargs):
            return "not valid json"

    router = AraniRouter(llm=GarbageLLM())
    for chat_turn in (
        "I wake up daily on regular days and start my day attending daily standup call on my laptop at 10:00 AM on every working day, after the meet I plan my tasks and check mails.",
        "also i am a part time freelancer as well. I can build things and delivery good solutions",
        "I usually code at night and prefer concise replies",
    ):
        res = router.classify(chat_turn)
        assert res["intent"] == "CHAT", f"Expected CHAT for {chat_turn!r}, got {res}"
        assert res["fallback"] is False
        assert router._fallback_classify(chat_turn, "invalid")["intent"] == "CHAT"
        assert router._fallback_classify(chat_turn, "invalid")["fallback"] is True

    # Real requests starting with "I ..." must still route to TASK
    for task_turn in (
        "I need a reminder every weekday at 10 AM",
        "I want you to build a script hello.py",
        "I am a freelancer, can you create a landing page?",
    ):
        res = router.classify(task_turn)
        assert res["intent"] == "TASK", f"Expected TASK for {task_turn!r}, got {res}"


def test_router_routes_connected_service_access_queries_to_tools():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for connected-service access queries")

    router = AraniRouter(llm=BoomLLM())
    for q in (
        "which workspace access do you have from my notion account",
        "do you have access to my notion workspace",
        "can you see my gmail inbox",
    ):
        res = router.classify(q)
        assert res["intent"] == "TASK", f"Expected TASK for {q!r}, got {res}"
        assert res.get("feature") == "connected_services"

    # Public trending/current queries mentioning a service name must still route to web_research
    pub = router.classify("what are the top 3 trending projects on github today")
    assert pub["intent"] == "TASK"
    assert pub.get("feature") == "web_research"


def test_router_delegates_ambiguous_service_mentions_and_preserves_llm_feature():
    calls = []

    class StructuredLLM:
        def generate(self, **kwargs):
            calls.append(kwargs["prompt"])
            if "Slack" in kwargs["prompt"]:
                return '{"intent":"QUESTION","feature":"none","reason":"Conceptual question."}'
            return '{"intent":"TASK","feature":"web_research","reason":"Needs live web lookup."}'

    router = AraniRouter(llm=StructuredLLM())
    q = router.classify("Which Slack features help async teams?")
    assert q["intent"] == "QUESTION"
    assert "feature" not in q

    t = router.classify("Are Rust jobs growing on GitHub?")
    assert t["intent"] == "TASK"
    assert t["feature"] == "web_research"
    assert len(calls) == 2
