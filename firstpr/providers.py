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
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from anthropic.lib.tools import ToolError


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
    own message (safe to show: providers don't echo keys back), so the web app can say what
    really failed."""

    def __init__(self, message: str, kind: str = "config", detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.detail = detail


def _error_detail(r: httpx.Response) -> str:
    """The human message from an error body. Gemini wraps it in a list: [{"error": {...}}]."""
    try:
        data = r.json()
    except ValueError:
        return r.text[:300]
    if isinstance(data, list) and data:
        data = data[0]
    err = data.get("error", data) if isinstance(data, dict) else {}
    msg = err.get("message") if isinstance(err, dict) else None
    return str(msg or r.text)[:300]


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


class ChatClient:
    """Minimal OpenAI-compatible chat client with retries for free-tier rate limits."""

    def __init__(
        self,
        provider: str,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 6,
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

    def _request(self, method: str, path: str, **kw) -> dict:
        delay = 5.0
        for attempt in range(self.max_retries + 1):
            try:
                r = self.http.request(method, path, **kw)
            except httpx.TransportError as e:
                # Dropped connections and timeouts are routine on free tiers; retry them like
                # a 503 instead of failing the whole run.
                if attempt < self.max_retries:
                    self.sleep(delay)
                    delay = min(delay * 2, 90)
                    continue
                raise ProviderError(
                    f"{self.provider.name} could not be reached after {self.max_retries} "
                    f"retries ({type(e).__name__}). Check your connection and try again.",
                    "network",
                    type(e).__name__,
                ) from e
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                wait = _retry_after(r) or delay
                self.sleep(min(wait, 90))
                delay = min(delay * 2, 90)
                continue
            if r.status_code >= 400:
                detail = _error_detail(r)
                name = self.provider.name
                if r.status_code == 401:
                    raise ProviderError(
                        f"{name} rejected the API key (401: {detail}). Check "
                        f"{self.provider.key_env} (a new key is at {self.provider.key_url}).",
                        "auth",
                        detail,
                    )
                if r.status_code == 429:
                    raise ProviderError(
                        f"{name} rate limit: still limited after {self.max_retries} retries "
                        f"({detail}). Free tiers allow only a few requests per minute and per "
                        "day; wait and try again, or try another --model.",
                        "rate_limit",
                        detail,
                    )
                # 403 is often "this model isn't on your plan", not a bad key, so say what
                # the provider said instead of guessing.
                raise ProviderError(f"{name} error {r.status_code}: {detail}", "api", detail)
            try:
                return r.json()
            except ValueError as e:
                detail = r.text[:200]
                raise ProviderError(
                    f"{self.provider.name} sent a response that isn't JSON: {detail!r}",
                    "api",
                    detail,
                ) from e
        raise AssertionError("unreachable")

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


def _tokens_from_error(detail: str) -> int | None:
    m = re.search(r"Limit (\d+)", detail)
    return int(m.group(1)) if m else None


class ContextBudget:
    """Keeps each request under a provider's token limit (e.g. Groq's free tier allows 8,000
    tokens per minute, and a single request counts in full). Old tool results are replaced
    with a short note, oldest first; the latest results and the model's own messages stay.
    Token counts are estimated from characters, conservatively."""

    CHARS_PER_TOKEN = 3.0  # JSON and code tokenize densely; under-estimating is what fails

    def __init__(self, tokens: int, output_tokens: int | None = None):
        self.tokens = tokens
        self.output_tokens = output_tokens or max(512, min(2048, tokens // 4))
        self.factor = 1.0

    @property
    def prompt_chars(self) -> int:
        return int((self.tokens - self.output_tokens - 300) * self.CHARS_PER_TOKEN * self.factor)

    def shrink(self) -> None:
        self.factor *= 0.75

    def cap_result(self, text: str) -> str:
        cap = max(800, self.prompt_chars // 3)
        if len(text) <= cap:
            return text
        return text[:cap] + f"\n... [cut at {cap} characters to fit the model's context limit]"

    @staticmethod
    def _size(messages: list[dict], schemas) -> int:
        return len(json.dumps(messages)) + len(json.dumps(schemas))

    def fit(self, messages: list[dict], schemas) -> None:
        limit = self.prompt_chars
        if self._size(messages, schemas) <= limit:
            return
        # The newest round of tool results (after the last assistant message) is what the
        # model is working on; trim everything older first, oldest first.
        last_assistant = max(
            (i for i, m in enumerate(messages) if m.get("role") == "assistant"), default=-1
        )
        for i, m in enumerate(messages):
            if self._size(messages, schemas) <= limit:
                return
            if m.get("role") == "tool" and i < last_assistant and m.get("content") != TRIMMED:
                m["content"] = TRIMMED
        # Still too big: cut the newest results down to share what's left.
        newest = [m for m in messages[last_assistant + 1 :] if m.get("role") == "tool"]
        if newest:
            over = self._size(messages, schemas) - limit
            if over > 0:
                per = max(300, max(len(m["content"]) for m in newest) - over // len(newest))
                for m in newest:
                    if len(m["content"]) > per:
                        m["content"] = m["content"][:per] + "\n... [cut to fit the context limit]"


def context_budget(provider: Provider) -> ContextBudget | None:
    """FIRSTPR_CONTEXT_TOKENS overrides the provider's default (0 turns trimming off)."""
    raw = os.environ.get("FIRSTPR_CONTEXT_TOKENS", "").strip()
    tokens = int(raw) if raw.isdigit() else provider.context_tokens
    return ContextBudget(tokens) if tokens else None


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
) -> tuple[str, str]:
    """The agent loop: call the model, run the tools it asks for, repeat until it stops calling
    tools. Returns (final text, why it stopped early or "")."""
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
    final_text = ""
    cutoffs = 0
    simplified = bool(budget)
    for _ in range(max_iterations):
        if budget:
            budget.fit(messages, schemas)
        data = None
        for attempt in range(3):
            try:
                data = client.chat(model=model, messages=messages, tools=schemas, **extra)
                break
            except ProviderError as e:
                if e.kind != "api" or attempt == 2:
                    raise
                if _TOO_LARGE.search(e.detail):
                    # Our estimate was off for this tokenizer; squeeze harder and resend.
                    budget = budget or ContextBudget(_tokens_from_error(e.detail) or 8000)
                    budget.shrink()
                    extra["max_tokens"] = budget.output_tokens
                    log("📏 request too large for the model's limit; trimming more and retrying")
                    budget.fit(messages, schemas)
                elif not simplified and _SCHEMA_ERROR.search(e.detail):
                    # Some providers reject parts of standard JSON Schema; retry without them.
                    log("⚙️ provider rejected the tool schemas; retrying with simplified ones")
                    schemas, simplified = simplify_schema(schemas), True
                else:
                    raise
        usage.add_openai(data.get("usage") or {})
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        calls = msg.get("tool_calls") or []
        text = (msg.get("content") or "").strip() if isinstance(msg.get("content"), str) else ""
        if not calls and choice.get("finish_reason") == "length" and cutoffs < 2:
            # The reply hit max_tokens before it finished; ask for a short one instead of
            # treating a half-sentence as the final answer.
            cutoffs += 1
            if text:
                messages.append({"role": "assistant", "content": text})
            messages.append(
                {
                    "role": "user",
                    "content": "Your reply was cut off. Be brief: call the next tool, "
                    "or give a two-sentence final summary.",
                }
            )
            continue
        if not calls:
            return text, ""
        if text:
            log(f"💭 {text}")
        messages.append(_clean(msg))
        for call in calls:
            fn = call.get("function") or {}
            result = _call_tool(by_name, fn.get("name", ""), fn.get("arguments"))
            if budget:
                result = budget.cap_result(result)
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
        final_text = text
        if max_cost_usd is not None and usage.cost_usd >= max_cost_usd:
            return final_text, f"stopped at the ${max_cost_usd:.2f} cost cap"
        if should_stop and should_stop():
            return final_text, "stopped on request"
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
