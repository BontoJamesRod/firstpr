"""Run the FirstPR agent on providers with an OpenAI-compatible API (Gemini, Groq, OpenRouter).

Several of these have a free tier, so FirstPR can run without paying for an API key. This is a
second agent loop next to the Claude one in agent.py. It drives the *same* tool objects from
`make_tools()` (their name, docstring and JSON schema map straight onto OpenAI "functions"), so
tools are never defined twice. See docs/decisions.md (013).

Plain httpx, no extra SDK: the protocol is one POST to /chat/completions per turn.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass

import httpx
from anthropic.lib.tools import ToolError

from .memory import issue_id_from_url


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    key_env: str
    key_url: str
    # Models change every few months (Groq retired llama-3.3-70b in 2026), so nothing is
    # hard-coded: FirstPR lists the provider's live models and takes the first one matching
    # these patterns, in order, else falls back to pick_model's general rule.
    preferred: tuple[str, ...] = ()
    # Max tokens one request may use (prompt + reply), when the provider's free tier is that
    # small; None means no trimming. Groq's free tier: 8,000 tokens per minute per model.
    context_tokens: int | None = None


PROVIDERS = {
    "gemini": Provider(
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
        "https://aistudio.google.com/apikey",
    ),
    "groq": Provider(
        "groq",
        "https://api.groq.com/openai/v1",
        "GROQ_API_KEY",
        "https://console.groq.com/keys",
        ("gpt-oss-120b", "kimi-k2", "llama-4-maverick", "gpt-oss-20b"),
        8000,
    ),
    "openrouter": Provider(
        "openrouter",
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/keys",
    ),
}

ALL_PROVIDERS = ("anthropic", *PROVIDERS)


class ProviderError(RuntimeError):
    """`kind` is "auth", "rate_limit", "config", "network" or "api"; `detail` is the provider's
    own message, for the owner of the key (it can name their account, so the web app logs it and
    shows visitors something plainer). `code` is the provider's error code, e.g. Groq's
    "tool_use_failed"."""

    def __init__(self, message: str, kind: str = "config", detail: str = "", code: str = ""):
        super().__init__(message)
        self.kind = kind
        self.detail = detail
        self.code = code


class RunStopped(Exception):
    """Stop was requested while ChatClient was waiting to retry."""


STOPPED = "stopped on request"


def _json_body(r: httpx.Response) -> dict | None:
    """The response's JSON object; None when it isn't JSON. Gemini wraps errors in a list:
    [{"error": {...}}]."""
    try:
        data = r.json()
    except ValueError:
        return None
    if isinstance(data, list) and data:
        data = data[0]
    return data if isinstance(data, dict) else {}


def _hidden_error(body: dict, chat: bool) -> tuple[int, dict] | None:
    """(status, error) for a failure sent as HTTP 200, else None.

    OpenRouter does this when the model behind it fails: an "error" next to or inside the choices.
    A chat reply without choices counts too. Taken as an answer, each would end the run silently.
    """
    choices = body.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    choice = choice if isinstance(choice, dict) else {}
    err = body.get("error") or choice.get("error")
    if not err and choice.get("finish_reason") == "error":
        err = "the model stopped with an error"
    if not err and chat and not choice:
        err = "the reply had no choices"
    if not err:
        return None
    err = err if isinstance(err, dict) else {"message": str(err)}
    code = str(err.get("code"))
    return (int(code) if re.fullmatch(r"[45]\d\d", code) else 502), err


def _has_key(env: str) -> bool:
    value = os.environ.get(env, "").strip()
    return bool(value) and not value.endswith("...")


def default_provider() -> str:
    """FIRSTPR_PROVIDER if set, else the first provider whose key is in the environment
    (Claude first), else "anthropic" (whose missing-key message explains the free options)."""
    chosen = os.environ.get("FIRSTPR_PROVIDER", "").strip().lower()
    if chosen:
        if chosen not in ALL_PROVIDERS:
            raise ProviderError(
                f"FIRSTPR_PROVIDER={chosen!r} isn't one of {', '.join(ALL_PROVIDERS)}"
            )
        return chosen
    if _has_key("ANTHROPIC_API_KEY"):
        return "anthropic"
    for p in PROVIDERS.values():
        if _has_key(p.key_env):
            return p.name
    return "anthropic"


def missing_key_message(provider: str) -> str | None:
    """None when the provider's key is set, else what to tell the user."""
    if provider == "anthropic":
        if _has_key("ANTHROPIC_API_KEY"):
            return None
        return (
            "No API key found. Put one of these in the .env file in the project folder:\n"
            "  GEMINI_API_KEY=...     free tier, key at https://aistudio.google.com/apikey\n"
            "  GROQ_API_KEY=...       free tier, key at https://console.groq.com/keys\n"
            "  ANTHROPIC_API_KEY=...  paid, key at https://console.anthropic.com\n"
            "(No key at all? Run FirstPR inside Claude Code instead: see docs/getting-started.md)"
        )
    p = PROVIDERS[provider]
    if _has_key(p.key_env):
        return None
    return (
        f"{p.key_env} is not set. Get a free key at {p.key_url} and put this line in the .env "
        f"file in the project folder:\n  {p.key_env}=your-key"
    )


def provider_key(name: str) -> str:
    msg = missing_key_message(name)
    if msg:
        raise ProviderError(msg)
    return os.environ[PROVIDERS[name].key_env].strip()


def tool_schemas(tools) -> list[dict]:
    """`@beta_tool` objects -> OpenAI function-calling definitions."""
    out = []
    for t in tools:
        d = t.to_dict()
        out.append(
            {
                "type": "function",
                "function": {
                    "name": d["name"],
                    "description": d.get("description", ""),
                    "parameters": d["input_schema"],
                },
            }
        )
    return out


_SCHEMA_EXTRAS = ("additionalProperties", "title", "default", "$schema")
_SCHEMA_ERROR = re.compile(r"additionalProperties|title|default|\$schema|schema|Unknown name", re.I)


def simplify_schema(node):
    """Drop JSON Schema keywords some providers reject in tool parameters."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k in _SCHEMA_EXTRAS:
                continue
            if k == "properties" and isinstance(v, dict):
                # keys here are parameter names (a parameter may be called "title"), not keywords
                out[k] = {name: simplify_schema(sub) for name, sub in v.items()}
            else:
                out[k] = simplify_schema(v)
        return out
    if isinstance(node, list):
        return [simplify_schema(x) for x in node]
    return node


_SKIP_MODEL = re.compile(
    r"embed|image|imagen|tts|audio|live|vision|veo|aqa|learnlm|gemma|robotics|computer"
    r"|whisper|guard|compound|playai|orpheus|allam|distil",
    re.I,
)


def pick_model(ids: list[str], preferred: tuple[str, ...] = ()) -> str | None:
    """Pick a sensible default from a provider's model list: the newest stable "flash" chat
    model (fast, and on the free tier), else the newest stable chat model.

    >>> pick_model(["models/gemini-2.0-flash", "models/gemini-2.5-flash", "models/gemini-2.5-pro"])
    'gemini-2.5-flash'
    """

    def version(mid: str) -> tuple:
        return tuple(int(x) for x in re.findall(r"\d+", mid.split("/")[-1])[:2])

    # Gemini lists "models/gemini-2.5-flash" but takes "gemini-2.5-flash"; OpenRouter ids
    # are "vendor/model" and must keep the vendor.
    names = [i.removeprefix("models/") for i in ids]
    chat = [n for n in names if not _SKIP_MODEL.search(n)]
    for pattern in preferred:
        matches = sorted(n for n in chat if pattern in n)
        if matches:
            return matches[0]
    # \d{4} drops dated snapshots ("-09-2026") but keeps sizes like "120b"
    stable = [n for n in chat if not re.search(r"preview|exp|latest|\d{4}", n)] or chat
    for pool in (
        [n for n in stable if "flash" in n and "lite" not in n],
        [n for n in stable if n.endswith(":free")],
        stable,
    ):
        if pool:
            return max(pool, key=lambda n: (version(n), -len(n)))
    return None


MAX_WAIT = 90  # seconds; the longest single wait before a retry
RETRY_STATUSES = (429, 500, 502, 503, 504)


def _duration(seconds: float) -> str:
    if seconds < 120:
        return f"{math.ceil(seconds)} seconds"
    if seconds < 2 * 3600:
        return f"{math.ceil(seconds / 60)} minutes"
    return f"{math.ceil(seconds / 3600)} hours"


class ChatClient:
    """Minimal OpenAI-compatible chat client with retries for free-tier rate limits.

    `should_stop` is checked about once a second during the waits between retries (they can add
    up to minutes); when it turns true, the request raises RunStopped."""

    def __init__(
        self,
        provider: str,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 6,
        should_stop: Callable[[], bool] | None = None,
    ):
        self.provider = PROVIDERS[provider]
        key = api_key or provider_key(provider)
        self.http = httpx.Client(
            base_url=self.provider.base_url,
            headers={"Authorization": f"Bearer {key}"},
            timeout=180,
            transport=transport,
        )
        self.sleep = sleep
        self.max_retries = max_retries
        self.should_stop = should_stop

    def _wait(self, seconds: float) -> None:
        if self.should_stop is None:
            self.sleep(seconds)
            return
        while not self.should_stop():
            if seconds <= 0:
                return
            self.sleep(min(seconds, 1.0))
            seconds -= 1.0
        raise RunStopped

    def _request(self, method: str, path: str, **kw) -> dict:
        delay = 5.0
        for attempt in range(self.max_retries + 1):
            try:
                r = self.http.request(method, path, **kw)
            except httpx.TransportError as e:
                # Dropped connections and timeouts are routine on free tiers; retry them like
                # a 503 instead of failing the whole run.
                if attempt < self.max_retries:
                    self._wait(delay)
                    delay = min(delay * 2, MAX_WAIT)
                    continue
                raise ProviderError(
                    f"{self.provider.name} could not be reached after {self.max_retries} "
                    f"retries ({type(e).__name__}). Check your connection and try again.",
                    "network",
                    type(e).__name__,
                ) from e
            status, body = r.status_code, _json_body(r)
            err = (body or {}).get("error") or body
            if status < 400:
                if body is None:
                    raise ProviderError(
                        f"{self.provider.name} sent a response that isn't JSON: {r.text[:200]!r}",
                        "api",
                        r.text[:200],
                    )
                hidden = _hidden_error(body, chat=method == "POST")
                if hidden is None:
                    return body
                status, err = hidden
            asked = _retry_after(r)
            # A long wait is usually a daily quota: retrying sooner can't work, so don't hold up
            # the run for it.
            too_long = status == 429 and asked is not None and asked > MAX_WAIT
            if status in RETRY_STATUSES and attempt < self.max_retries and not too_long:
                self._wait(min(asked or delay, MAX_WAIT))
                delay = min(delay * 2, MAX_WAIT)
                continue
            raise self._error(status, err, r.text, asked if too_long else None)
        raise AssertionError("unreachable")

    def _error(self, status: int, err, text: str, asked: float | None) -> ProviderError:
        name = self.provider.name
        err = err if isinstance(err, dict) else {"message": err}
        detail, code = str(err.get("message") or text)[:300], str(err.get("code") or "")
        if status == 401:
            return ProviderError(
                f"{name} rejected the API key (401: {detail}). Check "
                f"{self.provider.key_env} (a new key is at {self.provider.key_url}).",
                "auth",
                detail,
                code,
            )
        if status == 429:
            problem = (
                f"it asks to wait {_duration(asked)} before the next request ({detail})"
                if asked
                else f"still limited after {self.max_retries} retries ({detail})"
            )
            return ProviderError(
                f"{name} rate limit: {problem}. Free tiers allow only a few requests per minute "
                "and per day; wait and try again, or try another --model.",
                "rate_limit",
                detail,
                code,
            )
        # 403 is often "this model isn't on your plan", not a bad key, so say what the provider
        # said instead of guessing.
        return ProviderError(f"{name} error {status}: {detail}", "api", detail, code)

    def list_models(self) -> list[str]:
        data = self._request("GET", "/models")
        return [m.get("id", "") for m in data.get("data", []) if m.get("id")]

    def resolve_model(self, model: str | None) -> str:
        chosen = model or os.environ.get("FIRSTPR_MODEL")
        if chosen:
            return chosen
        picked = pick_model(self.list_models(), self.provider.preferred)
        if not picked:
            raise ProviderError(f"couldn't find a chat model on {self.provider.name}; use --model")
        return picked

    def chat(self, **body) -> dict:
        return self._request("POST", "/chat/completions", json=body)


def _retry_after(r: httpx.Response) -> float | None:
    """Seconds from a Retry-After header; None for missing, HTTP-date, negative or NaN values
    (time.sleep raises on those)."""
    try:
        wait = float(r.headers.get("retry-after", ""))
    except ValueError:
        return None
    return wait if math.isfinite(wait) and wait >= 0 else None


def _clean(msg: dict) -> dict:
    """The assistant message to send back next turn. Kept nearly verbatim on purpose: Gemini
    attaches thought signatures to tool calls (`extra_content`) and needs them returned."""
    keep = {k: v for k, v in msg.items() if v is not None and k not in ("refusal", "annotations")}
    keep["role"] = "assistant"
    if "content" not in keep:
        keep["content"] = ""
    return keep


_TOO_LARGE = re.compile(
    r"request too large|too many tokens|context length|context window|maximum context|"
    r"reduce (the length|your message)",
    re.I,
)
TRIMMED = (
    "[older tool result removed to fit the model's context limit; "
    "call the tool again if you need it]"
)
CUT = "\n... [cut to fit the context limit]"


def _tokens_from_error(detail: str) -> int | None:
    m = re.search(r"(?:Limit|maximum context length is) (\d[\d,]*)", detail)
    return int(m.group(1).replace(",", "")) if m else None


def _rounds(messages: list[dict]) -> list[list[dict]]:
    """What follows the system prompt and the task, split into rounds: an assistant message plus
    everything up to the next one. Dropping a whole round keeps every tool call with its result."""
    rounds: list[list[dict]] = [[]]
    for m in messages[2:]:
        if m.get("role") == "assistant":
            rounds.append([])
        rounds[-1].append(m)
    return [r for r in rounds if r]


def _tool_results(messages: list[dict]) -> list[dict]:
    return [m for m in messages if m.get("role") == "tool"]


def _receipts(messages: list[dict]) -> list[tuple[dict, str]]:
    """(tool result, issue) for each brief a round submitted successfully."""
    out = []
    calls = messages[0].get("tool_calls") or []
    # Matched by position, as run_loop appends them: some providers send no call ids.
    for call, result in zip(calls, _tool_results(messages), strict=False):
        fn = call.get("function") or {}
        failed = result["content"].startswith(("Error:", TRIMMED))  # receipts are never trimmed
        if fn.get("name") == "submit_brief" and not failed:
            args = fn.get("arguments") or "{}"
            args = args if isinstance(args, dict) else json.loads(args)
            url = str(args.get("issue_url", ""))
            out.append((result, issue_id_from_url(url) or url))
    return out


def _issue_result(messages: list[dict]) -> dict | None:
    """The result of a round's successful read_issue call: what the model is working on."""
    calls = messages[0].get("tool_calls") or []
    for call, result in zip(calls, _tool_results(messages), strict=False):
        name = (call.get("function") or {}).get("name")
        if name == "read_issue" and not result["content"].startswith(("Error:", TRIMMED)):
            return result
    return None


class Steps:
    """What a run has done so far, one short line per tool call.

    A small context limit removes old results, and a live run on Groq then started over again and
    again: it read one issue five times and never wrote a brief. This list outlives the results.
    It holds only the model's own calls, no text from issues or repositories, because it goes into
    the task message, which the model obeys.
    """

    MAX_CHARS = 1200

    def __init__(self):
        self.counts: dict[str, int] = {}
        self.failed: set[str] = set()

    def add(self, name: str, raw_args, result: str) -> str:
        """Record a call. Returns its result, with a remark in front if it was made before."""
        try:
            args = raw_args if isinstance(raw_args, dict) else json.loads(raw_args or "{}")
            values = [str(v) for v in args.values() if v not in ("", None)]
        except (ValueError, AttributeError):
            return result  # not a usable call; the error says so
        if name == "submit_brief":
            return result  # receipts are kept on their own
        line = " ".join(f"{name} {' '.join(values)}".split())[:140]
        self.counts[line] = self.counts.pop(line, 0) + 1  # newest last
        if result.startswith("Error:"):
            self.failed.add(line)
            return result
        self.failed.discard(line)
        if (n := self.counts[line]) == 1:
            return result
        return (
            f"[You have now made this exact call {n} times. Don't start over: use this result, "
            f"then take a new step or call submit_brief.]\n{result}"
        )

    def __str__(self) -> str:
        lines: list[str] = []
        room = self.MAX_CHARS
        for line, n in reversed(self.counts.items()):
            text = line + (f" (x{n})" if n > 1 else "") + (" FAILED" if line in self.failed else "")
            room -= len(text) + 3
            if room < 0:
                lines.append("...")
                break
            lines.append(text)
        return "\n".join(f"- {x}" for x in reversed(lines))


class ContextBudget:
    """Keeps each request under a provider's token limit (e.g. Groq's free tier allows 8,000
    tokens per minute, and a single request counts in full). See `fit` for what goes first.
    Token counts are estimated from characters, conservatively."""

    CHARS_PER_TOKEN = 3.0  # until the provider reports real counts; see `learn`
    KEPT_ISSUE = 900  # characters kept of the issue being worked on
    MIN_RESULT = 300  # the newest tool results are never cut below this many characters

    def __init__(self, tokens: int, output_tokens: int | None = None):
        self.tokens = tokens
        self.output_tokens = output_tokens or max(512, min(2048, tokens // 4))
        self.factor = 1.0
        self.chars_per_token = self.CHARS_PER_TOKEN
        self._worst_ratio = float("inf")
        self.steps: Steps | None = None
        self._task: str | None = None  # the task's own text, once a note is added to it
        self._briefed: list[str] = []  # issues whose submit_brief round was dropped

    @property
    def prompt_chars(self) -> int:
        return int((self.tokens - self.output_tokens - 300) * self.chars_per_token * self.factor)

    def learn(self, sent: int, prompt_tokens) -> None:
        """Use the provider's own count. The first guess is low on purpose, and on a small limit
        that wasted a quarter of the room. The densest request so far decides, with a margin."""
        if isinstance(prompt_tokens, int) and prompt_tokens >= 500:
            self._worst_ratio = min(self._worst_ratio, sent / prompt_tokens)
            self.chars_per_token = max(self.CHARS_PER_TOKEN, min(4.0, 0.92 * self._worst_ratio))

    def shrink(self, sent: int) -> None:
        """The provider refused a request of `sent` characters: aim lower, and below that size."""
        self.factor *= 0.75
        if self.prompt_chars >= sent:
            self.factor *= 0.75 * sent / self.prompt_chars

    def cap_result(self, text: str) -> str:
        cap = max(800, self.prompt_chars // 3)
        if len(text) <= cap:
            return text
        return text[:cap] + f"\n... [cut at {cap} characters to fit the model's context limit]"

    @staticmethod
    def _size(messages: list[dict], schemas) -> int:
        return len(json.dumps(messages)) + len(json.dumps(schemas))

    def fit(self, messages: list[dict], schemas) -> None:
        """Shrink `messages` in place until they fit, giving up the least useful first:

        1. older tool results become a short note, oldest first;
        2. whole older rounds go, oldest first (the notes and the model's own messages add up);
        3. the newest results are cut to share the room that's left.

        The system prompt, the task, the list of steps, the start of the issue being worked on and
        the receipts of submitted briefs always stay."""

        def fits() -> bool:
            return self._size(messages, schemas) <= self.prompt_chars

        if fits():
            return
        rounds = _rounds(messages)
        # The newest tool results are what the model is working on, also after a nudge.
        newest = max((i for i, r in enumerate(rounds) if _tool_results(r)), default=0)
        issue = next(filter(None, map(_issue_result, reversed(rounds))), None)
        if self.steps:
            self._write_note(messages[1])
        for r in rounds[:newest]:
            receipts = [m for m, _ in _receipts(r)]
            for m in _tool_results(r):
                if m is issue:
                    if len(m["content"]) > self.KEPT_ISSUE + len(CUT):
                        m["content"] = m["content"][: self.KEPT_ISSUE] + CUT
                        if fits():
                            return
                    continue
                if len(m["content"]) > len(TRIMMED) and not any(m is x for x in receipts):
                    m["content"] = TRIMMED
                    if fits():
                        return
        start = 2
        for r in rounds[:newest]:
            if any(m is issue for m in r):
                start += len(r)
                continue
            del messages[start : start + len(r)]
            self._note_dropped(messages[1], [issue for _, issue in _receipts(r)])
            if fits():
                return
        results = [(m, m["content"]) for m in _tool_results(messages)]
        # The highest cap that fits, so short results stay whole and long ones share the rest.
        low, high = self.MIN_RESULT, max((len(text) for _, text in results), default=0)
        while low < high:
            cap = (low + high + 1) // 2
            self._cut(results, cap)
            low, high = (cap, high) if fits() else (low, cap - 1)
        self._cut(results, low)

    @staticmethod
    def _cut(results: list[tuple[dict, str]], cap: int) -> None:
        for m, text in results:
            m["content"] = text if len(text) <= cap + len(CUT) else text[:cap] + CUT

    def _note_dropped(self, task: dict, briefed: list[str]) -> None:
        """Say in the task message that rounds are gone and which issues already have a brief, or
        the model would brief them again. Not a message of its own: some models insist on
        alternating user and assistant messages."""
        self._briefed += briefed
        self._write_note(task)

    def _write_note(self, task: dict) -> None:
        if self._task is None:
            self._task = task["content"]
        note = "Earlier steps were removed to fit the context limit."
        if self.steps and self.steps.counts:
            note += (
                " You already did these, oldest first. Continue from here, don't start over:\n"
                f"{self.steps}\n"
            )
        if self._briefed:
            note += f" Briefs already submitted (don't redo them): {', '.join(self._briefed)}."
        task["content"] = f"{self._task}\n\n[{note}]"


def context_budget(provider: Provider) -> ContextBudget | None:
    """FIRSTPR_CONTEXT_TOKENS overrides the provider's default (0 turns trimming off)."""
    raw = os.environ.get("FIRSTPR_CONTEXT_TOKENS", "").strip()
    tokens = int(raw) if raw.isdigit() else provider.context_tokens
    return ContextBudget(tokens) if tokens else None


# The provider refused the model's own tool call (Groq answers 400 "tool_use_failed").
_BAD_CALL = re.compile(
    r"tool_use_failed|failed to call a function|tool call validation failed|"
    r"failed to parse tool call",
    re.I,
)
MAX_BAD_CALLS = 3  # per run
WRAP_UP_AT = (6, 3)  # turns left when the model is told to finish
MAX_STALLS = 2  # replies in a row without a tool call or a finished answer


def run_loop(
    client: ChatClient,
    model: str,
    system: str,
    task: str,
    tools,
    usage,
    log: Callable[[str], None] = print,
    max_iterations: int = 40,
    max_cost_usd: float | None = None,
    should_stop: Callable[[], bool] | None = None,
    held_back: Collection[str] = (),
) -> tuple[str, str]:
    """The agent loop: call the model, run the tools it asks for, repeat until it stops calling
    tools. Returns (final text, why it stopped early or "").

    `held_back` names the issues whose brief was sent back and hasn't come again. A model that
    finishes anyway is reminded once: small ones do the fix and then forget to hand it in."""
    if should_stop:
        client.should_stop = should_stop  # Stop must also end the client's waits
    by_name = {t.name: t for t in tools}
    schemas = tool_schemas(tools)
    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": task},
    ]
    budget = context_budget(client.provider)
    extra: dict = {}
    if budget:
        schemas = simplify_schema(schemas)  # every character counts against a small limit
        extra["max_tokens"] = budget.output_tokens
        if "gpt-oss" in model:
            # its hidden reasoning counts against max_tokens; keep it short
            extra["reasoning_effort"] = "low"
        log(f"📏 small context limit ({budget.tokens:,} tokens): older tool results get trimmed")
    steps = Steps()
    if budget:
        budget.steps = steps
    final_text = ""
    stalls = bad_calls = 0
    reminded = False
    simplified = bool(budget)
    for turn in range(max_iterations):
        if turn and should_stop and should_stop():
            return final_text, STOPPED
        left = max_iterations - turn
        if left in WRAP_UP_AT and turn >= max(WRAP_UP_AT) and "submit_brief" in by_name:
            log(f"⏳ {left} steps left; asking the model to finish")
            messages.append(
                {
                    "role": "user",
                    "content": f"Only {left} steps are left. Don't search for more issues. If the "
                    "issue you checked holds up, call submit_brief now, using only what you read, "
                    "and list what you couldn't confirm in open_questions. If it doesn't hold up, "
                    "say why in two sentences instead.",
                }
            )
        if budget:
            budget.fit(messages, schemas)
        data = None
        for attempt in range(3):
            try:
                data = client.chat(model=model, messages=messages, tools=schemas, **extra)
                break
            except RunStopped:
                return final_text, STOPPED
            except ProviderError as e:
                if e.kind == "api" and _BAD_CALL.search(f"{e.code} {e.detail}"):
                    if bad_calls >= MAX_BAD_CALLS:
                        raise
                    # A slip by the model, not a broken request: let it try again.
                    bad_calls += 1
                    log("🔁 the model's tool call was malformed; asking it to try again")
                    messages.append(
                        {
                            "role": "user",
                            "content": f"Your last tool call was invalid: {e.detail}\nSend it "
                            "again with valid JSON arguments that match the tool's parameters.",
                        }
                    )
                    break
                if e.kind != "api" or attempt == 2:
                    raise
                if _TOO_LARGE.search(e.detail):
                    # Our estimate was off for this tokenizer; squeeze harder and resend.
                    budget = budget or ContextBudget(_tokens_from_error(e.detail) or 8000)
                    budget.steps = steps
                    budget.shrink(budget._size(messages, schemas))
                    extra["max_tokens"] = budget.output_tokens
                    log("📏 request too large for the model's limit; trimming more and retrying")
                    budget.fit(messages, schemas)
                elif not simplified and _SCHEMA_ERROR.search(e.detail):
                    # Some providers reject parts of standard JSON Schema; retry without them.
                    log("⚙️ provider rejected the tool schemas; retrying with simplified ones")
                    schemas, simplified = simplify_schema(schemas), True
                else:
                    raise
        if data is None:
            continue
        usage.add_openai(data.get("usage") or {})
        if budget:
            sent = budget._size(messages, schemas)
            budget.learn(sent, (data.get("usage") or {}).get("prompt_tokens"))
        choice = data["choices"][0]
        msg = choice.get("message") or {}
        calls = msg.get("tool_calls") or []
        text = (msg.get("content") or "").strip() if isinstance(msg.get("content"), str) else ""
        if not calls:
            cut_off = choice.get("finish_reason") == "length"
            if text and not cut_off:
                if not held_back or reminded:
                    return text, ""
                reminded = True
                log("🔁 the brief was sent back and not handed in again; asking for it")
                messages.append({"role": "assistant", "content": text})
                messages.append(
                    {
                        "role": "user",
                        "content": f"The brief for {', '.join(held_back)} was sent back and is NOT "
                        "saved yet. Call submit_brief again with every field filled in, corrected "
                        "with what you have read since. Then give a two-sentence final summary.",
                    }
                )
                continue
            # Not an answer: the reply hit max_tokens before it finished, or it is empty (Gemini
            # sends that for a malformed tool call). Ask again instead of ending on it.
            if stalls >= MAX_STALLS:
                why = "getting cut off" if cut_off else "coming back empty"
                return text, f"stopped because the model's replies kept {why}"
            stalls += 1
            if cut_off:
                problem = "Your reply was cut off. Be brief: call the next tool"
            else:
                log("🔁 the model sent an empty reply; asking it to go on")
                problem = (
                    "Your last reply was empty, or its tool call was malformed. Call the next "
                    "tool with valid JSON arguments"
                )
            if text:
                messages.append({"role": "assistant", "content": text})
            messages.append(
                {"role": "user", "content": f"{problem}, or give a two-sentence final summary."}
            )
            continue
        stalls = 0
        if text:
            log(f"💭 {text}")
        messages.append(_clean(msg))
        for call in calls:
            fn = call.get("function") or {}
            result = _call_tool(by_name, fn.get("name", ""), fn.get("arguments"))
            result = steps.add(fn.get("name", ""), fn.get("arguments"), result)
            if budget:
                result = budget.cap_result(result)
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
        final_text = text
        if max_cost_usd is not None and usage.cost_usd >= max_cost_usd:
            return final_text, f"stopped at the ${max_cost_usd:.2f} cost cap"
    return final_text, f"stopped after hitting max_iterations={max_iterations}"


def _validation_details(e: Exception) -> str:
    """'Invalid arguments' alone doesn't let a model fix its call; name the bad fields."""
    cause = e.__cause__
    errors = getattr(cause, "errors", None)
    if not callable(errors):
        return ""
    parts = []
    for err in errors()[:8]:
        field = ".".join(str(x) for x in err.get("loc", ())) or "(arguments)"
        parts.append(f"{field}: {err.get('msg', 'invalid')}")
    return " (" + "; ".join(parts) + ")" if parts else ""


def _call_tool(by_name: dict, name: str, raw_args) -> str:
    tool = by_name.get(name)
    if tool is None:
        return f"Error: there is no tool named {name!r}. Available: {', '.join(by_name)}"
    try:
        args = raw_args if isinstance(raw_args, dict) else json.loads(raw_args or "{}")
    except ValueError:
        return f"Error: the arguments for {name} were not valid JSON; send a JSON object."
    try:
        result = tool.call(args)
    except ToolError as e:
        return f"Error: {e}"
    except Exception as e:  # bad argument types, etc.: tell the model, like the Claude runner
        return f"Error: {e}{_validation_details(e)}"
    return result if isinstance(result, str) else json.dumps(result)
