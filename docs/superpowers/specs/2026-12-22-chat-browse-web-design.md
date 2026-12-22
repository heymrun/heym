# Chat: `browse_web`, a browser the user can watch

Date: 2026-12-22
Status: implemented (local diff, not committed)

## Goal

`load_url` reads one page. People also ask for things that need a browser: "open heym.run, scroll
down and take a screenshot", "search this catalogue for X", "fill in this contact form". The new
chat tool `browse_web` does the task step by step with the chat's own model and credential, and
shows the browser while it works, with a mouse pointer.

## Decisions

- One tool, `browse_web(url, task, send_form)`, with its own short loop. Separate click and scroll
  tools would fill the chat with rows and use up the turn's 66 rounds. The Playwright node's AI
  step needs a call back from the sandbox to the backend and cannot be watched.
- Scope: browsing, search and ordinary forms. No passwords, one-time codes or payment details, and
  a filled form is sent only when the user asked for that.
- The model never writes code. It picks from a fixed list of actions.
- Heym shows the browser under the running step. Heym Work (Chat and Spaces) opens it in the
  right panel, where files open.

## Parts

| Part | Role |
| --- | --- |
| `services/chat_browser/driver.py` | Runs in the sandbox: Chromium, the egress guard, actions, frames |
| `services/chat_browser/session.py` | Starts the sandbox, talks to the driver over stdio, always removes it |
| `services/chat_browser/agent.py` | The loop: page view, model, actions, limits |
| `services/chat_browser/scope.py` | Which sites a run may open by address, and which files it may save |
| `services/chat_browser/frames.py` | The newest frame of a run, on the shared workspace disk |
| `api/chat_browser.py` | The tool for a turn: schema, prompt, audit, Drive, events |
| `GET /api/chats/{id}/browser/{run_id}/frame` | The newest frame, for whoever may open the conversation |
| `components/Chat/ChatBrowserView.vue` | Presentational view (frame, address, pointer) with its full-screen lightbox, also used by Work |
| Work: `components/preview/BrowserSteps.vue` | The steps under the picture, with status and time |

## Sandbox session

The Playwright sandbox (`HEYM_PLAYWRIGHT_SANDBOX`: container, pod, or a child process for native
development) stays open for one tool call. The driver travels as the first line on stdin, then JSON
lines go both ways. The browser uses the settings of "Reduce automation flags", like `load_url`.

The sandbox ends when the task ends, on Stop, on the time limit, and when the backend goes away
(stdin closes; the driver also has its own deadline). Everything it prints is untrusted: frames
must be JPEG and at most 1 MB, text is cut, coordinates are clamped.

## Egress

`load_url` checks the given address only. Here a hostile page can steer the model, so every
connection is checked. The browser reaches the network only through a small proxy inside the
sandbox, which resolves the host, refuses it unless every address is public, and dials the address
it checked. Redirects, subresources, page scripts, WebSockets and DNS rebinding all pass through it.
It uses the code of `ssrf_guard`. `HEYM_HTTP_ALLOW_PRIVATE_URLS=true` lifts the block.

WebRTC is the one feature that would send UDP past a proxy. Two things stop it: the shared stealth
script replaces `RTCPeerConnection` in every frame and popup, and Chromium is started with
`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`. Measured with Chromium 145: the switch
works in the headless build the Linux sandbox uses, but not in the full Chrome that native
development on macOS starts, where only the script applies. WebTransport refuses to connect when a
proxy is set.

## The loop

Each round the model sees the task, the address, the title, visible text (6,000 characters) and a
numbered list of controls (120), and the images of the page in order, with address and size (30). It never sees the chat history, memory or credentials, so a page
has nothing to extract. Older page views are dropped from the prompt. Limits: 30 actions, 4 minutes,
and `HEYM_CHAT_BROWSER_MAX_SESSIONS` (4) browsers at once per instance.
`HEYM_CHAT_BROWSER_ENABLED=false` removes the tool.

The driver, not the prompt, enforces the form rules:

- Password, one-time code and card fields are refused by input type, `autocomplete` and field name;
  a value that is a card number is refused in any field.
- After typing into a form that is not a search, pressing its buttons or Enter is refused unless
  `send_form` is set. The run then ends with a screenshot and the chat asks the user.

A CAPTCHA is not solved; the run ends and says so.

## Images, downloads and staying on the site

The first test with a real model failed: asked to "find the images and download the first one", it
had neither an image list nor a download, so it went through public proxies and page readers for 29
steps, and the chat then built a workflow. Three changes:

- The page view lists the images, and `download` saves an image, a linked file or what a download
  button gives. It goes through the same proxy, which counts the bytes: 25 MB a file, 10 files and
  60 MB a run. A download the page starts by itself is dropped. Programs, installers and scripts are
  refused by ending and by their first bytes. Drive serves every file as an attachment.
- `open` and `download` take an address only when the task names its site, the run was there, or a
  page linked to it. Other names are refused without a DNS lookup.
- After 3 failed actions in a row the model is told to finish, and after 7 the run ends.

Files and screenshots of a run in a team conversation (a Space) carry the conversation as their
session and start shared with the team, in the commit that saves them, when the user is on that
team. Each share is audited as `drive.team_sharing_update`.

## Live view

Chat events are stored and replayed on reconnect, so pictures stay out of the stream. The driver
takes a JPEG once a second when the page changed (35 to 80 KB). The backend keeps only the newest one
on disk and emits a small `browser_frame` event (run, number, address, pointer). Clients then
fetch the picture. `browser_closed` ends the view and the file is deleted. A headless page has no
pointer, so clients draw it from the coordinates and the page is not touched.

Each action is a `browser_step` event when it starts and when it ends, with its text, status and
time. Typed text is never part of it. Work lists the steps under the picture; Heym shows the current
one on the running step.

Screenshots the task asks for go to Drive, like downloads.

## Not repeated, audited, traced

`browse_web` is not on the read-only list, so Regenerate does not run it again. The API layer writes
`chat.browse_web` with host and path only, and `denied` for refused addresses. The model calls of a
run are one LLM trace under the conversation's session.

## Known limits

- The browser starts signed out and closed runs keep nothing. After a "send it" the form is filled
  again.
- A page can send data from a control that is neither in a form nor a button; the send rule covers
  forms and buttons.
- MCP and A2A clients get the answer, the screenshots and the files, not the live view.
