"""The OpenAI-compatible loop (free-tier providers), against a fake provider. Offline."""

from __future__ import annotations

import json

import httpx
import pytest
from anthropic import beta_tool
from anthropic.lib.tools import ToolError

from firstpr.agent import Usage, run_agent
from firstpr.providers import (
    ChatClient,
    ProviderError,
    default_provider,
    missing_key_message,
    pick_model,
    run_loop,
    tool_schemas,
)

KEYS = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for k in (*KEYS, "FIRSTPR_PROVIDER", "FIRSTPR_MODEL", "FIRSTPR_CONTEXT_TOKENS"):
        monkeypatch.delenv(k, raising=False)


@beta_tool
def add(a: int, b: int) -> str:
    """Add two numbers.

    Args:
        a: first
        b: second
    """
    return str(a + b)


@beta_tool
def fail() -> str:
    """Always fails."""
    raise ToolError("not cloned yet, call clone_repo first")


def tool_call(name: str, args: dict, call_id: str = "c1", **extra) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
        **extra,
    }


def reply(content: str | None = None, calls: list | None = None) -> dict:
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = calls
    return {
        "choices": [{"message": msg}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
    }


class FakeProvider:
    """Replays scripted responses and records each request body."""

    def __init__(self, responses: list, models: list[str] | None = None):
        self.responses = list(responses)
        self.models = models or []
        self.bodies: list[dict] = []
        self.headers: list = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.headers.append(request.headers)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        self.bodies.append(json.loads(request.content))
        r = self.responses.pop(0)
        return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)


def client_for(fake: FakeProvider, provider: str = "gemini", sleeps: list | None = None):
    return ChatClient(
        provider,
        api_key="test-key",
        transport=httpx.MockTransport(fake),
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
    )


def test_tool_schemas_map_beta_tools_to_openai_functions():
    (schema,) = tool_schemas([add])
    assert schema["type"] == "function"
    fn = schema["function"]
    assert fn["name"] == "add" and fn["description"].startswith("Add two numbers")
    assert fn["parameters"]["required"] == ["a", "b"]


def test_loop_runs_tools_and_returns_final_text():
    fake = FakeProvider(
        [
            reply("Let me add.", [tool_call("add", {"a": 2, "b": 3})]),
            reply("The answer is 5."),
        ]
    )
    usage, logs = Usage(prices=(0, 0, 0, 0)), []
    text, stopped = run_loop(client_for(fake), "m", "system", "task", [add], usage, log=logs.append)
    assert (text, stopped) == ("The answer is 5.", "")
    first, second = fake.bodies
    assert first["messages"][0] == {"role": "system", "content": "system"}
    assert first["tools"][0]["function"]["name"] == "add"
    tool_msg = second["messages"][-1]
    assert tool_msg == {"role": "tool", "tool_call_id": "c1", "content": "5"}
    assert usage.turns == 2 and usage.input_tokens == 200 and usage.cost_usd == 0
    assert logs == ["💭 Let me add."]
    assert fake.headers[0]["authorization"] == "Bearer test-key"


def test_gemini_thought_signatures_are_sent_back():
    sig = {"google": {"thought_signature": "abc"}}
    fake = FakeProvider(
        [reply(None, [tool_call("add", {"a": 1, "b": 1}, extra_content=sig)]), reply("2")]
    )
    run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assistant = fake.bodies[1]["messages"][2]
    assert assistant["role"] == "assistant" and assistant["content"] == ""
    assert assistant["tool_calls"][0]["extra_content"] == sig


def test_tool_errors_unknown_tools_and_bad_json_go_back_to_the_model():
    bad_json = {"id": "c3", "type": "function", "function": {"name": "add", "arguments": "{oops"}}
    fake = FakeProvider(
        [
            reply(None, [tool_call("fail", {}, "c1"), tool_call("nope", {}, "c2"), bad_json]),
            reply("gave up"),
        ]
    )
    run_loop(client_for(fake), "m", "s", "t", [add, fail], Usage())
    results = [m["content"] for m in fake.bodies[1]["messages"] if m["role"] == "tool"]
    assert results[0] == "Error: not cloned yet, call clone_repo first"
    assert "no tool named 'nope'" in results[1]
    assert "not valid JSON" in results[2]


def test_rate_limits_are_retried_with_retry_after():
    sleeps: list[float] = []
    fake = FakeProvider(
        [httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(503), reply("ok")]
    )
    text, _ = run_loop(client_for(fake, sleeps=sleeps), "m", "s", "t", [add], Usage())
    assert text == "ok" and sleeps == [7.0, 10.0]


def test_persistent_rate_limit_and_bad_key_raise_clear_errors():
    fake = FakeProvider([httpx.Response(429)] * 10)
    with pytest.raises(ProviderError, match="rate limit"):
        run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    fake = FakeProvider([httpx.Response(401)])
    with pytest.raises(ProviderError, match="GEMINI_API_KEY"):
        run_loop(client_for(fake), "m", "s", "t", [add], Usage())


def test_loop_stops_at_max_iterations_and_on_request():
    loop_forever = [reply(None, [tool_call("add", {"a": 1, "b": 1})])] * 5
    _, stopped = run_loop(
        client_for(FakeProvider(loop_forever)), "m", "s", "t", [add], Usage(), max_iterations=3
    )
    assert "max_iterations=3" in stopped
    _, stopped = run_loop(
        client_for(FakeProvider(loop_forever)), "m", "s", "t", [add], Usage(),
        should_stop=lambda: True,
    )  # fmt: skip
    assert stopped == "stopped on request"


def test_pick_model_prefers_newest_stable_flash():
    ids = [
        "models/gemini-2.0-flash",
        "models/gemini-2.5-flash",
        "models/gemini-2.5-flash-lite",
        "models/gemini-2.5-pro",
        "models/gemini-3.0-flash-preview-09-2026",
        "models/text-embedding-004",
        "models/gemini-2.5-flash-image",
    ]
    assert pick_model(ids) == "gemini-2.5-flash"
    assert pick_model(["meta/llama:free", "x/big"]) == "meta/llama:free"
    assert pick_model(["models/text-embedding-004"]) is None


def test_model_is_resolved_from_flag_env_or_provider_list(monkeypatch):
    fake = FakeProvider([], models=["models/gemini-2.5-flash", "models/gemini-2.5-pro"])
    c = client_for(fake)
    assert c.resolve_model(None) == "gemini-2.5-flash"
    assert c.resolve_model("gemini-2.5-pro") == "gemini-2.5-pro"
    monkeypatch.setenv("FIRSTPR_MODEL", "from-env")
    assert c.resolve_model(None) == "from-env"


def test_default_provider_follows_the_keys_in_env(monkeypatch):
    assert default_provider() == "anthropic"
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-real")
    assert default_provider() == "gemini"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-...")  # unfilled placeholder: ignored
    assert default_provider() == "gemini"
    monkeypatch.setenv("FIRSTPR_PROVIDER", "groq")
    assert default_provider() == "groq"
    monkeypatch.setenv("FIRSTPR_PROVIDER", "nope")
    with pytest.raises(ProviderError):
        default_provider()


def test_missing_key_messages_point_at_free_options(monkeypatch):
    assert "GEMINI_API_KEY" in missing_key_message("anthropic")
    assert "aistudio.google.com" in missing_key_message("gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-real")
    assert missing_key_message("gemini") is None
    with pytest.raises(ProviderError):
        ChatClient("groq")  # no GROQ_API_KEY


def test_run_agent_on_a_free_provider_submits_a_brief(tmp_path):
    """End to end through run_agent: the real tools, a fake provider, no network."""
    good = {
        "repo": "a/b",
        "issue_url": "https://github.com/a/b/issues/1",
        "title": "Fix the thing",
        "difficulty": 2,
        "fit_reason": "small and well scoped",
        "summary": "s",
        "files_to_change": ["x.py"],
        "files_to_read": [],
        "setup_steps": ["pip install -e ."],
        "suggested_approach": ["edit x.py"],
        "open_questions": [],
    }
    bad = {k: v for k, v in good.items() if k != "difficulty"}
    fake = FakeProvider(
        [
            reply(None, [tool_call("submit_brief", bad, "c1")]),
            reply(None, [tool_call("submit_brief", good, "c2")]),
            reply("Found one issue."),
        ]
    )
    logs: list[str] = []
    briefs, summary, usage = run_agent(
        "beginner",
        count=1,
        workspace_dir=str(tmp_path),
        log=logs.append,
        use_sandbox=False,
        use_memory=False,
        provider="gemini",
        model="gemini-test",
        chat_client=client_for(fake),
        github=_NoLinks(),  # stay offline: submit_brief would ask GitHub about linked PRs
    )
    assert summary == "Found one issue."
    assert [b.title for b in briefs] == ["Fix the thing"]
    assert usage.cost_usd == 0 and usage.turns == 3
    assert "🤖 model: gemini/gemini-test" in logs
    assert fake.bodies[0]["model"] == "gemini-test"
    names = {t["function"]["name"] for t in fake.bodies[0]["tools"]}
    assert {"search_issues", "read_issue", "clone_repo", "submit_brief"} <= names
    # the bad call came back with the field to fix, so the model can correct itself
    first_result = fake.bodies[1]["messages"][-1]["content"]
    assert first_result.startswith("Error:") and "difficulty" in first_result


def test_errors_carry_the_providers_own_message():
    body = [
        {
            "error": {
                "code": 403,
                "message": "Model not available on the free tier",
                "status": "PERMISSION_DENIED",
            }
        }
    ]
    fake = FakeProvider([httpx.Response(403, json=body)])
    with pytest.raises(ProviderError) as info:
        run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert info.value.kind == "api"  # a 403 isn't assumed to be a bad key
    assert info.value.detail == "Model not available on the free tier"


def test_web_explains_provider_errors_without_their_text():
    pytest.importorskip("fastapi")
    from firstpr.web import _public_error

    assert "key is missing" in _public_error(ProviderError("x", "auth", "bad key"))
    assert "rate-limiting" in _public_error(ProviderError("x", "rate_limit", "quota"))
    # the provider's own text can name the server's account, so it stays in the server log
    msg = _public_error(ProviderError("x", "api", "org_01secret: model not available"))
    assert msg == "The AI service returned an error. Please try again in a minute."


def test_rejected_schemas_are_simplified_and_retried_once():
    bad = {
        "error": {"message": 'Invalid JSON payload received. Unknown name "additionalProperties"'}
    }
    fake = FakeProvider([httpx.Response(400, json=bad), reply("ok")])
    logs: list[str] = []
    text, _ = run_loop(client_for(fake), "m", "s", "t", [add], Usage(), log=logs.append)
    assert text == "ok" and any("simplified" in line for line in logs)
    params = fake.bodies[1]["tools"][0]["function"]["parameters"]
    assert "additionalProperties" not in params
    assert "title" not in params["properties"]["a"]
    assert set(params["properties"]) == {"a", "b"}


def test_simplify_schema_keeps_parameters_named_like_keywords():
    from firstpr.providers import simplify_schema

    schema = {"title": "X", "properties": {"title": {"type": "string", "title": "Title"}}}
    assert simplify_schema(schema) == {"properties": {"title": {"type": "string"}}}


def test_groq_model_comes_from_the_live_list_not_a_hardcoded_name():
    live = [
        "whisper-large-v3",
        "meta-llama/llama-guard-4-12b",
        "groq/compound",
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
        "moonshotai/kimi-k2-instruct-0905",
    ]
    fake = FakeProvider([], models=live)
    assert client_for(fake, "groq").resolve_model(None) == "openai/gpt-oss-120b"
    # if the favourite is retired too, the next preference (then the general rule) still works
    fake = FakeProvider([], models=[m for m in live if "gpt-oss" not in m])
    assert client_for(fake, "groq").resolve_model(None) == "moonshotai/kimi-k2-instruct-0905"
    fake = FakeProvider([], models=["whisper-large-v3", "some/new-model-2"])
    assert client_for(fake, "groq").resolve_model(None) == "some/new-model-2"


def test_small_context_budget_trims_old_tool_results_first():
    from firstpr.providers import TRIMMED, ContextBudget

    budget = ContextBudget(3000, output_tokens=500)
    big = "x" * 4000
    messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "t"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
        {"role": "tool", "tool_call_id": "1", "content": big},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "2"}]},
        {"role": "tool", "tool_call_id": "2", "content": big},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "3"}]},
        {"role": "tool", "tool_call_id": "3", "content": "newest result"},
    ]
    budget.fit(messages, [])
    assert messages[3]["content"] == TRIMMED  # oldest goes first
    assert messages[-1]["content"] == "newest result"  # what the model is working on stays
    assert len(json.dumps(messages)) <= budget.prompt_chars
    assert budget.cap_result("y" * 50_000).endswith("context limit]")


def test_groq_requests_stay_under_the_free_tier_limit(monkeypatch):
    sent: list[int] = []

    class Recording(FakeProvider):
        def __call__(self, request):
            if request.url.path.endswith("/chat/completions"):
                sent.append(len(request.content))
            return super().__call__(request)

    @beta_tool
    def read_file(path: str) -> str:
        """Read a file.

        Args:
            path: file path
        """
        return "code " * 20_000  # ~100 KB, far over the budget

    calls = [reply(None, [tool_call("read_file", {"path": f"f{i}"}, f"c{i}")]) for i in range(5)]
    fake = Recording([*calls, reply("done")])
    logs: list[str] = []
    text, _ = run_loop(
        client_for(fake, "groq"), "openai/gpt-oss-120b", "sys", "task", [read_file], Usage(),
        log=logs.append,
    )  # fmt: skip
    assert text == "done"
    assert max(sent) < 8000 * 3  # chars; the budget keeps every request small
    body = fake.bodies[-1]
    assert body["max_tokens"] <= 2048 and body["reasoning_effort"] == "low"
    assert any("small context limit" in line for line in logs)


def test_request_too_large_is_trimmed_and_retried():
    too_large = {
        "error": {
            "message": "Request too large for model `x` on tokens per minute (TPM): Limit 8000, Requested 8193"
        }
    }
    fake = FakeProvider([httpx.Response(413, json=too_large), reply("ok")])
    logs: list[str] = []
    text, _ = run_loop(client_for(fake), "m", "s", "t", [add], Usage(), log=logs.append)
    assert text == "ok" and any("too large" in line for line in logs)
    assert fake.bodies[1]["max_tokens"] <= 2048


def test_a_cut_off_reply_gets_a_nudge_instead_of_ending_the_run():
    cut = {
        "choices": [
            {"message": {"role": "assistant", "content": "I will now"}, "finish_reason": "length"}
        ]
    }
    fake = FakeProvider([cut, reply("Final summary.")])
    text, _ = run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert text == "Final summary."
    assert "cut off" in fake.bodies[1]["messages"][-1]["content"]


class _NoLinks:
    def linked_prs(self, repo, number):
        return []


def test_network_errors_are_retried_then_reported_clearly():
    sleeps: list[float] = []
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json=reply("ok"))

    c = ChatClient("gemini", api_key="k", transport=httpx.MockTransport(flaky), sleep=sleeps.append)
    text, _ = run_loop(c, "m", "s", "t", [add], Usage())
    assert text == "ok" and sleeps == [5.0, 10.0]

    def down(request):
        raise httpx.ConnectError("no route", request=request)

    c = ChatClient("gemini", api_key="k", transport=httpx.MockTransport(down), sleep=lambda s: None)
    with pytest.raises(ProviderError, match="could not be reached") as info:
        run_loop(c, "m", "s", "t", [add], Usage())
    assert info.value.kind == "network"


@pytest.mark.parametrize("header", ["-5", "nan", "inf", "Wed, 21 Oct 2026 07:28:00 GMT", ""])
def test_bad_retry_after_values_fall_back_to_backoff(header):
    sleeps: list[float] = []
    fake = FakeProvider([httpx.Response(429, headers={"retry-after": header}), reply("ok")])
    text, _ = run_loop(client_for(fake, sleeps=sleeps), "m", "s", "t", [add], Usage())
    assert text == "ok" and sleeps == [5.0]


def test_non_json_success_is_a_clear_provider_error():
    fake = FakeProvider([httpx.Response(200, text="<html>proxy login</html>")])
    with pytest.raises(ProviderError, match="isn't JSON") as info:
        run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert info.value.kind == "api"


# ---- malformed tool calls ----------------------------------------------------------------


def bad_call(message: str, code: str | None = None) -> httpx.Response:
    return httpx.Response(400, json={"error": {"message": message, "code": code}})


@pytest.mark.parametrize(
    "message, code",
    [
        ("Failed to call a function. Please adjust your prompt.", "tool_use_failed"),
        ("Tool call validation failed: `/limit`: expected integer, but got string", None),
        ("The model produced something odd", "tool_use_failed"),  # the code alone is enough
    ],
)
def test_a_malformed_tool_call_goes_back_to_the_model(message, code):
    fake = FakeProvider(
        [
            reply(None, [tool_call("add", {"a": 1, "b": 2})]),
            bad_call(message, code),
            reply("done"),
        ]
    )
    text, stopped = run_loop(client_for(fake, "groq"), "m", "s", "t", [add], Usage())
    assert (text, stopped) == ("done", "")
    messages = fake.bodies[2]["messages"]
    assert messages[-1]["role"] == "user" and message in messages[-1]["content"]
    assert messages[-2]["content"] == "3"  # the work so far is kept


def test_malformed_tool_calls_are_forgiven_three_times_per_run():
    ok = reply(None, [tool_call("add", {"a": 1, "b": 2})])
    bad = bad_call("Failed to call a function.", "tool_use_failed")
    fake = FakeProvider([bad, ok, bad, ok, bad, ok, bad, reply("never reached")])
    with pytest.raises(ProviderError, match="Failed to call a function") as info:
        run_loop(client_for(fake, "groq"), "m", "s", "t", [add], Usage())
    assert (info.value.kind, info.value.code) == ("api", "tool_use_failed")
    assert len(fake.bodies) == 7


# ---- staying inside a small context limit ------------------------------------------------


def assert_tool_calls_are_answered(messages: list[dict]) -> None:
    """Every tool call is followed by its result, and every result has its call."""
    waiting: list[str] = []
    for m in messages:
        if m["role"] == "tool":
            assert m["tool_call_id"] == waiting.pop(0)
        else:
            assert waiting == []
            waiting = [c["id"] for c in m.get("tool_calls", [])]
    assert waiting == []


BRIEF = {
    "repo": "acme/demo",
    "issue_url": "https://github.com/acme/demo/issues/7",
    "title": "Fix the thing",
    "difficulty": 2,
    "fit_reason": "small",
    "summary": "s",
    "files_to_change": ["big.py"],
    "files_to_read": [],
    "setup_steps": [],
    "suggested_approach": ["Fix compute in big.py"],
    "open_questions": [],
}


@pytest.mark.parametrize("chars_per_token", [4.0, 3.0])
def test_a_long_groq_run_keeps_seeing_its_newest_results(tmp_path, chars_per_token):
    """The real tools and prompt against a server that enforces 8,000 tokens per request. Before,
    the model's own messages piled up until no room was left for results, then the run died."""
    clone = tmp_path / "acme__demo"
    (clone / ".git").mkdir(parents=True)
    (clone / "big.py").write_text("value = compute(1, 2)  # a comment\n" * 2000)
    turns = 30
    bodies: list[dict] = []

    def groq(request):
        body = json.loads(request.content)
        chars = len(json.dumps(body["messages"])) + len(json.dumps(body["tools"]))
        tokens = int(chars / chars_per_token) + body["max_tokens"]
        if tokens > 8000:
            error = {"message": f"Request too large: Limit 8000, Requested {tokens}"}
            return httpx.Response(413, json={"error": error})
        bodies.append(body)
        n = len(bodies)
        if n == turns:
            return httpx.Response(200, json=reply("done"))
        if n == 2:
            call = tool_call("submit_brief", BRIEF, f"c{n}")
        else:
            args = {"repo": "acme/demo", "path": "big.py", "start_line": n, "end_line": n + 150}
            call = tool_call("read_file", args, f"c{n}")
        answer = reply(None, [call])
        answer["choices"][0]["message"]["reasoning"] = "Now look at how the option is parsed. " * 5
        return httpx.Response(200, json=answer)

    briefs, summary, _ = run_agent(
        "beginner who knows Python",
        workspace_dir=str(tmp_path),
        log=lambda _: None,
        use_sandbox=False,
        use_memory=False,
        provider="groq",
        model="openai/gpt-oss-120b",
        chat_client=client_for(groq, "groq"),
        github=_NoLinks(),
        on_brief=lambda b: "/a/long/path/" * 12,  # a receipt longer than the trim note
    )
    assert summary == "done" and len(briefs) == 1 and len(bodies) == turns
    for body in bodies:
        assert_tool_calls_are_answered(body["messages"])
        system, task = body["messages"][:2]
        assert system == bodies[0]["messages"][0]
        assert task["content"].startswith(bodies[0]["messages"][1]["content"])
    for body in bodies[3:]:
        assert len(body["messages"][-1]["content"]) > 4000
        # the brief stays known: by its receipt, then by the note that replaces it
        assert "Brief saved" in str(body["messages"]) or "acme/demo#7" in str(body["messages"][1])
    assert "Briefs already submitted (don't redo them): acme/demo#7." in str(bodies[-1])


def conversation(rounds: list[list[tuple[str, dict, str]]]) -> list[dict]:
    """Messages for rounds of (tool, arguments, result), after a big system prompt."""
    messages = [{"role": "system", "content": "s" * 13_000}, {"role": "user", "content": "task"}]
    for i, calls in enumerate(rounds):
        ids = [f"c{i}-{j}" for j in range(len(calls))]
        made = [tool_call(name, args, id_) for (name, args, _), id_ in zip(calls, ids, strict=True)]
        messages.append({"role": "assistant", "content": "", "tool_calls": made})
        for (_, _, result), id_ in zip(calls, ids, strict=True):
            messages.append({"role": "tool", "tool_call_id": id_, "content": result})
    return messages


def fit(messages: list[dict]) -> None:
    from firstpr.providers import ContextBudget

    budget = ContextBudget(8000)
    budget.fit(messages, [])
    assert len(json.dumps(messages)) + 2 <= budget.prompt_chars
    assert_tool_calls_are_answered(messages)


def test_parallel_results_share_the_room_and_short_ones_stay_whole():
    long, short = "x" * 5762, "y" * 200
    messages = conversation([[("read", {}, r) for r in (long, short, long, short)]])
    fit(messages)
    sizes = [len(m["content"]) for m in messages if m["role"] == "tool"]
    assert sizes[1] == sizes[3] == 200
    assert sizes[0] == sizes[2] > 1000


def test_trimming_never_makes_an_old_result_longer():
    old = [[("search", {"p": i}, "no matches")] for i in range(5)]
    messages = conversation([*old, [("read", {}, "x" * 3000)], [("read", {}, "z" * 1500)]])
    fit(messages)
    results = [m["content"] for m in messages if m["role"] == "tool"]
    assert results[:5] == ["no matches"] * 5 and results[-1] == "z" * 1500
    assert results[5].startswith("[older tool result removed")


def test_dropped_rounds_only_report_briefs_that_were_accepted():
    rejected = {**BRIEF, "issue_url": "https://github.com/acme/demo/issues/8"}
    messages = conversation(
        [
            [("submit_brief", rejected, "Error: these files don't exist " + "x" * 200)],
            [("submit_brief", BRIEF, "Brief #1 saved.")],
            [("read", {"path": "p" * 2000}, "x" * 3000)],
            [("read", {}, "z" * 3000)],
        ]
    )
    fit(messages)
    assert messages[1]["content"].startswith("task")
    assert "acme/demo#7" in messages[1]["content"] and "#8" not in messages[1]["content"]
    assert messages[-1]["content"] == "z" * 3000


def test_the_newest_result_survives_a_nudge():
    messages = conversation([[("read", {}, "x" * 3000)], [("read", {}, "z" * 3500)]])
    messages += [
        {"role": "assistant", "content": "I will now"},
        {"role": "user", "content": "Your reply was cut off."},
    ]
    fit(messages)
    assert "z" * 3000 in messages[-3]["content"]


def test_the_limit_is_read_from_a_context_length_error():
    @beta_tool
    def read(path: str) -> str:
        """Read a file."""
        return "z" * 30_000

    error = {
        "message": "This endpoint's maximum context length is 131,072 tokens. However, you "
        "requested about 140000 tokens. Please reduce the length of the messages."
    }
    calls = [reply(None, [tool_call("read", {"path": "p"}, f"c{i}")]) for i in range(4)]
    fake = FakeProvider([*calls, httpx.Response(400, json={"error": error}), reply("done")])
    run_loop(client_for(fake, "openrouter"), "m", "s", "t", [read], Usage())
    refused, resent = (len(json.dumps(b["messages"])) for b in fake.bodies[-2:])
    # smaller than what was refused, but not cut down to the 8,000-token fallback
    assert 50_000 < resent < refused * 0.8


# ---- Stop and long waits -----------------------------------------------------------------


@pytest.mark.parametrize("failure", ["rate limit", "outage", "network"])
def test_stop_ends_a_wait_within_about_a_second(failure):
    slept: list[float] = []

    def down(request):
        if failure == "network":
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(429 if failure == "rate limit" else 503)

    c = ChatClient("groq", api_key="k", transport=httpx.MockTransport(down), sleep=slept.append)
    result = run_loop(c, "m", "s", "t", [add], Usage(), should_stop=lambda: len(slept) >= 3)
    assert result == ("", "stopped on request")
    assert slept == [1.0, 1.0, 1.0]


def test_waits_are_as_long_as_asked_when_nobody_stops():
    slept: list[float] = []
    fake = FakeProvider([httpx.Response(429, headers={"retry-after": "7.5"}), reply("ok")])
    text, _ = run_loop(
        client_for(fake, sleeps=slept), "m", "s", "t", [add], Usage(), should_stop=lambda: False
    )
    assert text == "ok" and sum(slept) == 7.5 and max(slept) <= 1


def test_briefs_are_kept_when_a_run_is_stopped_during_a_wait(tmp_path):
    slept: list[float] = []
    fake = FakeProvider(
        [reply(None, [tool_call("submit_brief", BRIEF)]), *[httpx.Response(429)] * 7]
    )
    briefs, summary, usage = run_agent(
        "beginner",
        workspace_dir=str(tmp_path),
        log=lambda _: None,
        use_sandbox=False,
        use_memory=False,
        provider="groq",
        model="m",
        chat_client=client_for(fake, "groq", slept),
        github=_NoLinks(),
        should_stop=lambda: bool(slept),
    )
    assert [b.title for b in briefs] == ["Fix the thing"]
    assert summary == "(stopped on request)" and usage.turns == 1 and slept == [1.0]


def test_stop_works_while_the_model_list_is_rate_limited(monkeypatch, tmp_path):
    from functools import partial

    from firstpr import providers

    slept: list[float] = []
    transport = httpx.MockTransport(lambda request: httpx.Response(429))
    offline = partial(ChatClient, api_key="k", transport=transport, sleep=slept.append)
    monkeypatch.setattr(providers, "ChatClient", offline)
    briefs, summary, _ = run_agent(
        "beginner",
        workspace_dir=str(tmp_path),
        log=lambda _: None,
        use_sandbox=False,
        use_memory=False,
        provider="groq",
        github=_NoLinks(),
        should_stop=lambda: bool(slept),
    )
    assert briefs == [] and summary == "(stopped on request)" and slept == [1.0]


@pytest.mark.parametrize(
    "asked, said", [("95", "95 seconds"), ("1800", "30 minutes"), ("20000", "6 hours")]
)
def test_a_long_retry_after_fails_at_once_and_says_how_long(asked, said):
    slept: list[float] = []
    fake = FakeProvider([httpx.Response(429, headers={"retry-after": asked}), reply("too soon")])
    with pytest.raises(ProviderError, match=f"wait {said}") as info:
        run_loop(client_for(fake, "groq", slept), "m", "s", "t", [add], Usage())
    assert info.value.kind == "rate_limit" and slept == [] and len(fake.bodies) == 1


# ---- failures that look like an answer ---------------------------------------------------


def choice(message: dict | None, finish: str, **extra) -> dict:
    return {"choices": [{"message": message, "finish_reason": finish, **extra}]}


UPSTREAM_DIED = {"code": 502, "message": "Upstream died"}
HIDDEN_ERRORS = [
    ({"error": {"code": 429, "message": "limited upstream"}}, "rate_limit", "limited upstream"),
    ({"error": "something broke"}, "api", "something broke"),
    (choice({"content": ""}, "error", error=UPSTREAM_DIED), "api", "Upstream died"),
    (choice({"content": "half an ans"}, "error"), "api", "stopped with an error"),
    ({"choices": []}, "api", "no choices"),
    ({}, "api", "no choices"),
]


@pytest.mark.parametrize("body, kind, detail", HIDDEN_ERRORS)
def test_errors_sent_as_http_200_are_retried_then_raised(body, kind, detail):
    fake = FakeProvider([body, reply("real answer")])
    result = run_loop(client_for(fake, "openrouter"), "m", "s", "t", [add], Usage())
    assert result == ("real answer", "")

    fake = FakeProvider([body] * 7)
    with pytest.raises(ProviderError, match=detail) as info:
        run_loop(client_for(fake, "openrouter"), "m", "s", "t", [add], Usage())
    assert info.value.kind == kind and fake.responses == []


def test_an_error_code_inside_http_200_is_respected():
    fake = FakeProvider([{"error": {"code": 401, "message": "No auth credentials found"}}])
    with pytest.raises(ProviderError) as info:
        run_loop(client_for(fake, "openrouter"), "m", "s", "t", [add], Usage())
    assert info.value.kind == "auth"  # like a real 401: no retries


MALFORMED = choice({"role": "assistant"}, "function_call_filter: MALFORMED_FUNCTION_CALL")
CUT_OFF = choice({"role": "assistant", "content": ""}, "length")


@pytest.mark.parametrize("empty", [MALFORMED, choice(None, "stop"), reply("  ")])
def test_an_empty_reply_gets_a_nudge(empty):
    fake = FakeProvider([empty, reply("Final summary.")])
    result = run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert result == ("Final summary.", "")
    assert "empty" in fake.bodies[1]["messages"][-1]["content"]


@pytest.mark.parametrize("bad, why", [(MALFORMED, "coming back empty"), (CUT_OFF, "cut off")])
def test_a_run_that_ends_without_an_answer_says_why(bad, why):
    fake = FakeProvider([bad] * 3)
    text, stopped = run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert text == "" and why in stopped


def test_only_cut_offs_in_a_row_end_the_run():
    ok = reply(None, [tool_call("add", {"a": 1, "b": 1})])
    fake = FakeProvider([CUT_OFF, ok, CUT_OFF, ok, CUT_OFF, ok, CUT_OFF, reply("final")])
    result = run_loop(client_for(fake), "m", "s", "t", [add], Usage())
    assert result == ("final", "")
