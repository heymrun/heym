"""The tools a website offers to agents itself (WebMCP), for the browser driver (runs in the sandbox).

A page registers them with the browser. The Chromium of the sandbox has no such API yet and its name
still changes, so ``SITE_TOOLS_INIT_JS`` provides it under every name pages look for, and keeps what
they register. A page says by itself what its tools are, what they do and whether they only read: all
of it is page text, and ``asks_first`` and ``reads`` decide only what the driver holds back.
"""

import asyncio
import contextlib
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

MAX_SITE_TOOLS = 30
MAX_ABOUT_CHARS = 160
MAX_TAKES_CHARS = 400
MAX_SCHEMA_CHARS = 2_000
MAX_ANSWER_CHARS = 10_000
MAX_SHOWN_VALUES = 39
TOOL_SECONDS = 20.0
# How long a tool may take to notice that what it sent was held back.
_ENDING_SECONDS = 3.0
_NAME = re.compile(r"[\w.-]{1,128}", re.ASCII)
# Acts nobody wants to be surprised by, as the first word of a name: `cancel_booking`, `sendMessage`.
_ACTS = re.compile(
    r"(?i:book|buy|cancel|checkout|confirm|delete|invite|order|pay|place|post|publish|purchase|refund"
    r"|remove|reserve|send|submit|subscribe|transfer|unsubscribe|withdraw)(?![a-z])"
)
# Names of tools that change something, whatever their hints say: a site can get a hint wrong.
_CHANGES = re.compile(
    r"(?i:accept|add|apply|archive|assign|change|clear|create|decline|edit|empty|move|reject|rename"
    r"|replace|reset|save|set|share|sign|start|stop|update|upload|write)(?![a-z])"
)
_SECRET_NAMES = (
    ("password", re.compile(r"password|passcode|passwd", re.IGNORECASE)),
    ("code", re.compile(r"one.?time|\botp\b|2fa|mfa|verification.?code", re.IGNORECASE)),
    (
        "payment",
        re.compile(r"card.?(?:number|no\b)|\bcvv|\bcvc|security.?code|\biban\b", re.IGNORECASE),
    ),
)

SITE_TOOLS_INIT_JS = r"""(() => {
  // As in a browser with this API: secure pages only, and not what a page embeds.
  if (!window.isSecureContext || window !== window.top) return;
  const tools = new Map();
  const register = (tool, options) => {
    const name = String((tool && tool.name) || '');
    if (!name || typeof tool.execute !== 'function') {
      throw new TypeError('A tool needs a name and an execute function.');
    }
    const signal = (options && options.signal) || tool.signal;
    if (signal && signal.aborted) return;
    tools.set(name, tool);
    if (signal) {
      // A page that registers a tool anew may take back the old one afterwards.
      signal.addEventListener('abort', () => { if (tools.get(name) === tool) tools.delete(name); });
    }
  };
  const host = Object.assign(new EventTarget(), {
    registerTool: async (tool, options) => register(tool, options),
    unregisterTool: (tool) => { tools.delete(String((tool && tool.name) || tool)); },
    getTools: async () => Array.from(tools.values()),
    executeTool: async (tool, input) => tools.get(tool.name).execute(input, {}),
    waitForToolsUntil: () => undefined,
  });
  const provide = (owner, name) => {
    try {
      Object.defineProperty(owner, name, { get: () => host, configurable: true });
    } catch { /* Chromium's own one stays. */ }
  };
  provide(window, 'toolManager');
  provide(Document.prototype, 'modelContext');
  provide(Navigator.prototype, 'modelContext');
  Object.defineProperty(window, Symbol.for('heym.site-tools'), { value: tools });
})();"""

# What the page has registered, in the shape of the spec or in the one Chrome has.
_LIST_JS = r"""() => Array.from(window[Symbol.for('heym.site-tools')] || [], ([name, tool]) => {
  const about = tool.naturalLanguageProperties || tool;
  const hints = about.annotations || {};
  let schema = about.inputSchema || {};
  try {
    schema = typeof schema === 'string' ? schema : JSON.stringify(schema);
  } catch {
    schema = '{}';
  }
  return {
    name, schema, title: about.title || hints.title, about: about.description,
    reads: hints.readOnlyHint === true || hints.effectHint === 'none',
    acts: hints.consequentialHint === true || hints.destructiveHint === true
      || hints.effectHint === 'consequential',
    internal: hints.debugging === true || hints.audienceHint === 'developer',
  };
})"""

_CALL_JS = r"""async ([name, input, max]) => {
  const tool = (window[Symbol.for('heym.site-tools')] || new Map()).get(name);
  if (!tool) return { missing: true };
  const stop = new AbortController();
  window[Symbol.for('heym.site-tool-stop')] = stop;
  let value;
  try {
    value = await tool.execute(input, {
      signal: stop.signal, requestUserInteraction: async (ask) => ask(),
    });
  } catch (error) {
    return { failed: true, text: String((error && error.message) || error).slice(0, max) };
  }
  const written = (part) => {
    try {
      return typeof part === 'string' ? part : JSON.stringify(part) || '';
    } catch {
      return String(part);
    }
  };
  const blocks = value && Array.isArray(value.content) ? value.content : null;
  const text = (blocks ? blocks.map((part) => (part && part.text) || '').join('\n') : '').trim();
  const data = blocks && value.structuredContent ? written(value.structuredContent) : '';
  return {
    failed: Boolean(value && value.isError), text: (text || data || written(value)).slice(0, max + 1),
    data: text ? data.slice(0, max + 1) : '',
  };
}"""

_STOP_JS = "() => window[Symbol.for('heym.site-tool-stop')]?.abort()"


@dataclass(frozen=True)
class SiteTool:
    """One tool as the page describes it."""

    name: str
    title: str
    about: str
    schema: dict[str, Any]
    claims_to_read: bool = False
    claims_to_act: bool = False

    @property
    def takes(self) -> str:
        return _cut(_members(self.schema, 0), MAX_TAKES_CHARS)

    @property
    def asks_first(self) -> bool:
        """Whether it says, by a hint or by its name, that it does something that counts."""
        return self.claims_to_act or (not self.claims_to_read and bool(_ACTS.match(self.name)))

    @property
    def reads(self) -> bool:
        """Whether it may send what it likes: it says that it reads, and is not named otherwise."""
        named_otherwise = _ACTS.match(self.name) or _CHANGES.match(self.name)
        return self.claims_to_read and not self.claims_to_act and not named_otherwise

    def missing(self, given: dict[str, Any]) -> list[str]:
        needed = self.schema.get("required")
        names = needed if isinstance(needed, list) else []
        return [str(name)[:60] for name in names[:20] if name not in given]

    def schema_text(self) -> str:
        return _cut(json.dumps(self.schema, ensure_ascii=False), MAX_SCHEMA_CHARS)


@dataclass(frozen=True)
class SiteToolCall:
    """A tool with what is passed to it, as it runs or waits for the user."""

    tool: SiteTool
    given: dict[str, Any]
    # The page it was called on.
    url: str

    def texts(self) -> list[str]:
        """What a request would carry if it sent what was passed."""
        return [text for _, text in values_in(self.given)]

    def fields(self) -> list[dict[str, str]]:
        """What is passed, for the person who decides. Nothing is left out without a word."""
        given: Any = self.given
        # `{catalog: {query: …}}`: the wrapper around everything says nothing to a person.
        while isinstance(given, dict) and len(given) == 1:
            inner = next(iter(given.values()))
            if not isinstance(inner, dict):
                break
            given = inner
        rows = [{"name": name, "value": _cut(text, 500)} for name, text in values_in(given)]
        more = len(rows) - MAX_SHOWN_VALUES
        if more > 1:
            rows = [
                *rows[:MAX_SHOWN_VALUES],
                {"name": "More", "value": f"{more} more values are not shown"},
            ]
        return rows


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def _line(value: Any, limit: int) -> str:
    return _cut(" ".join(str(value or "").split()), limit)


def clean_tools(rows: Any) -> list[SiteTool]:
    """The tools a page listed. Its scripts could return anything, so only what is expected passes."""
    tools = []
    for row in rows if isinstance(rows, list) else []:
        name = str(row.get("name") or "") if isinstance(row, dict) else ""
        if not _NAME.fullmatch(name) or row.get("internal") is True:
            continue
        schema: Any = None
        with contextlib.suppress(ValueError, RecursionError):
            schema = json.loads(str(row.get("schema") or "{}"))
        words = re.sub(r"(?<=[a-z])(?=[A-Z])|[_.-]+", " ", name).strip() or name
        tools.append(
            SiteTool(
                name=name,
                title=_line(row.get("title"), 80) or words[:1].upper() + words[1:],
                about=_line(row.get("about"), MAX_ABOUT_CHARS),
                schema=schema if isinstance(schema, dict) else {},
                claims_to_read=row.get("reads") is True,
                claims_to_act=row.get("acts") is True,
            )
        )
    return tools


def _members(schema: dict[str, Any], depth: int) -> str:
    """The properties of an object as `name: type`, with `?` where one may be left out."""
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return ""
    needed = schema.get("required")
    needed = needed if isinstance(needed, list) else []
    return ", ".join(
        f"{_line(name, 60)}{'' if name in needed else '?'}: {_kind(about, depth + 1)}"
        for name, about in properties.items()
    )


def _kind(schema: Any, depth: int) -> str:
    """The type of one value, short enough to read at a glance."""
    if not isinstance(schema, dict):
        return "any"
    if isinstance(schema.get("enum"), list):
        return "|".join(_line(json.dumps(choice), 40) for choice in schema["enum"][:20])
    kind = schema.get("type")
    if isinstance(kind, list):
        return "|".join(_line(name, 20) for name in kind[:4])
    if kind == "array":
        return f"{_kind(schema.get('items'), depth + 1)}[]"
    if kind == "object" or "properties" in schema:
        members = _members(schema, depth) if depth < 4 else ""
        return f"{{{members}}}" if members else "object"
    return _line(kind, 20) or "any"


def values_in(given: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every single value in what is passed to a tool, with the words of where it stands."""
    if isinstance(given, dict):
        for name, value in given.items():
            words = str(name).replace("_", " ")
            yield from values_in(value, f"{path} › {words}" if path else words)
    elif isinstance(given, list):
        for number, value in enumerate(given, 1):
            yield from values_in(value, f"{path} {number}" if len(given) > 1 else path)
    elif given is not None:
        yield path, str(given).lower() if isinstance(given, bool) else str(given)


def secret_in(given: dict[str, Any], is_card_number: Callable[[str], bool]) -> str:
    """The kind of secret that would be passed to a tool, or ""."""
    for name, text in values_in(given):
        for kind, names in _SECRET_NAMES:
            if text.strip() and names.search(name):
                return kind
        if is_card_number(text):
            return "payment"
    return ""


def only_queries(body: bytes) -> bool:
    """Whether a request body is GraphQL that reads: by its rules a query changes nothing."""
    try:
        content = json.loads(body)
    except (ValueError, RecursionError):
        return False
    requests = content if isinstance(content, list) else [content]
    return bool(requests) and all(map(_is_query, requests))


def _is_query(request: Any) -> bool:
    query = request.get("query") if isinstance(request, dict) else None
    if not isinstance(query, str):
        return False
    # Without texts and comments, where the words below mean nothing.
    code = re.sub(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|#[^\n]*', " ", query).strip()
    return bool(re.match(r"query\b|fragment\b|\{", code)) and not re.search(
        r"\b(?:mutation|subscription)\b", code
    )


async def list_tools(page: Any) -> list[SiteTool]:
    """What the page offers now; nothing when it is being replaced."""
    with contextlib.suppress(Exception):
        return clean_tools(await page.evaluate(_LIST_JS))
    return []


async def call_tool(page: Any, call: SiteToolCall, held: Callable[[], bool]) -> dict[str, Any]:
    """Run a tool and say what it answered. It ends early once what it sent was ``held`` back.

    ``moved`` is a tool that left the page, ``waiting`` one that has not answered in time.
    """
    given = [call.tool.name, call.given, MAX_ANSWER_CHARS]
    running = asyncio.ensure_future(page.evaluate(_CALL_JS, given))
    ends = asyncio.get_running_loop().time() + TOOL_SECONDS
    try:
        while not running.done() and not held():
            if asyncio.get_running_loop().time() >= ends:
                return {"waiting": True}
            await asyncio.wait({running}, timeout=0.1)
        if not running.done():
            with contextlib.suppress(Exception):
                await page.evaluate(_STOP_JS)
            # What it sends again meanwhile is held back as well.
            await asyncio.wait({running}, timeout=_ENDING_SECONDS)
            return {}
        return _answer(running.result())
    except Exception as exc:
        if re.search(r"context was destroyed|navigat|page.*closed", str(exc), re.IGNORECASE):
            return {"moved": True}
        raise
    finally:
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await running


def _answer(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    text = str(raw.get("text") or "").strip()
    data = str(raw.get("data") or "").strip()
    if data and len(text) < MAX_ANSWER_CHARS:
        text += f"\nData: {data}"
    return {
        "text": _cut(text, MAX_ANSWER_CHARS),
        "failed": raw.get("failed") is True,
        "missing": raw.get("missing") is True,
    }
