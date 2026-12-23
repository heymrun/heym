"""``offer_browser_task``: the model suggests a browser task, and the user starts it with one click.

It is only for clients that draw the offer (``browser_offer`` in the message), which is Heym Work.
The tool opens nothing: the client reads the call's arguments from the stored reply, and a "Yes"
comes back as an ordinary message that carries them. A task in Heym Work itself (``in_work``) goes
to the Work assistant instead, which works in the user's own tab; the browser has no way in there.
"""

from __future__ import annotations

from typing import Any

OFFER_BROWSER_TASK_TOOL = "offer_browser_task"
MAX_TITLE_CHARS = 80

OFFER_BROWSER_TASK_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": OFFER_BROWSER_TASK_TOOL,
        "description": (
            "Offer to do for the user what your answer tells them to do themselves, on a website "
            "or in Heym Work. It opens nothing: the user sees one short question with Yes and No "
            "under your answer. At most once in a reply."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": (
                        "The task in 3 to 8 words, in the user's language, e.g. \"Create a LinkedIn "
                        'company page". It is all the user sees of the task, so no address and no '
                        "details."
                    ),
                },
                "url": {
                    "type": "string",
                    "description": (
                        "The page where it is done, the same one your answer links. Leave it out "
                        "only with `agent` or `in_work`."
                    ),
                },
                "in_work": {
                    "type": "boolean",
                    "description": (
                        "True when it is done in Heym Work itself, such as its menu, a page, a "
                        "board, a Space or Settings. The Work assistant then does it on the user's "
                        "screen. Pass no `url` and no `agent`, and write `task` as a direction to "
                        'it in one or two sentences, with the names of the buttons, e.g. "Open '
                        'Add to sidebar in the menu and ask me which page or board to add".'
                    ),
                },
                "task": {
                    "type": "string",
                    "description": (
                        "The whole task as `browse_web` takes it: complete in itself, with every "
                        "value from the conversation it needs, in the user's language."
                    ),
                },
                "agent": {
                    "type": "string",
                    "description": (
                        "The name of the user's browser agent for this website, when there is one."
                    ),
                },
            },
            "required": ["title", "task"],
        },
    },
}

OFFER_RULES = """\
- When your answer tells the user to do something on a website themselves, such as opening a page to \
change a setting, register, book, compare or fill in a form, call `offer_browser_task` once before you \
write the answer. Heym shows the question whether to do it for them under your answer, with Yes and No. \
Write the answer as usual, with the link to the page, and never ask that question yourself.
- The same goes for an answer that explains how to do something in Heym Work, where the user is right \
now, for example how to add an item to its menu, pin a widget or change a setting there: call \
`offer_browser_task` with `in_work`. What your own tools can do, do or propose yourself instead.
- Do not offer it for links that are only sources or further reading, for a step that is nothing but a \
password or a payment, or for a task the user already said no to. When the user asks you to do it, call \
`browse_web` right away instead of offering it.
- The user's Yes is a message that carries the `url`, `task` and `agent` of your offer. Call `browse_web` \
with them right away, without asking again. Only when the website needs a sign-in and no browser agent \
fits, offer to set one up first.
"""


def offer_args(args: dict[str, Any], url: str, max_task_chars: int) -> dict[str, Any]:
    """The offer as the client reads it from the stored call."""
    shown: dict[str, Any] = {
        "title": " ".join(str(args.get("title") or "").split())[:MAX_TITLE_CHARS],
        "task": str(args.get("task") or "").strip()[:max_task_chars],
    }
    if str(args.get("in_work")).lower() == "true":
        shown["in_work"] = True
    else:
        shown["url"] = url[:2_000]
        shown["agent"] = str(args.get("agent") or "").strip().removeprefix("@")[:100]
    return {name: value for name, value in shown.items() if value}
