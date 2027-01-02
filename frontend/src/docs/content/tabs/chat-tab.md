# Chat Tab

The **Chat** tab provides a direct LLM chat interface. Use it to test models, ask questions, run existing workflows, or create a new workflow from a natural-language request.

<img src="/features/nav/chat-light.webp" alt="Chat page with a question and an answer that compares two offers in a table" loading="lazy" style="width:100%;border-radius:12px;margin:16px 0">

## Setup

1. Select a [credential](./credentials-tab.md) (API key for OpenAI, Google, etc.)
2. Choose a model from the dropdown (models are loaded from the selected credential)
3. Start typing to send messages

You can also start a conversation from the chat box on the [Workflows tab](./workflows-tab.md). It sends your first message and opens the new conversation here with the answer already streaming.

## Features

- **Global variables context** – Your [Global Variables](../reference/global-variables.md) are available to the LLM, so you can ask about or reference stored values
- **Workspace template context** – Shared workflow and node templates in your workspace are included as context, so Chat can answer questions about available templates
- **Long-running agent** – Chat keeps working on the backend even if the browser closes, so you can come back from another device and continue the same conversation
- **Workflow creation** – Ask Chat to create or change a workflow, and it saves the workflow, test-runs it with sample inputs, fixes what failed, and finishes when a run passes. See [Creating Workflows](#creating-workflows)
- **One-time jobs** – Ask Chat to send an email, post a message or add a row once. It asks first, runs the job one time in a temporary workflow, and deletes that workflow. See [Doing Something Once](#doing-something-once)
- **Cleaning up** – Chat changes the workflow or file it made before instead of adding another one, and deletes copies and test leftovers after you confirm. See [Cleaning Up Copies](#cleaning-up-copies)
- **Workflow folders** – Ask Chat to create, rename or move a folder, put workflows in it, or delete it. See [Organizing Workflows in Folders](#organizing-workflows-in-folders)
- **Kanban boards** – Ask naturally to add, assign, move, update or comment on a task, list your overdue tasks or what waits for a review, or create and arrange boards and columns. When you have multiple boards and do not name one, Chat presents a board picker before creating a card. See [Board › From Chat and MCP](./board-tab.md#from-chat-and-mcp)
- **Queued follow-ups** – Send more messages while an answer is streaming. Queued messages are persisted, can be edited or deleted before they start, and run in order after the active response
- **Send now** – Click **Send now** beside a queued message to stop the active reply and send that message immediately. The partial reply stays in the conversation, followed by your message and the new answer. The message keeps its files and chosen model; the other queued messages remain and resume in order afterward
- **Changing direction** – After **Send now**, your latest message controls the task. A cancelled question stays as context and is not another pending job. Interrupted requests appear as **cancelled** in Traces and run history, including ones stopped before the model answers
- **Planning pauses** – When Chat needs planning details, it asks clarification questions and pauses queued follow-ups until you answer. After the planning answer finishes, queued messages resume
- **Credentials** – When a workflow Chat creates or edits needs a credential, Chat asks which one to use, offers to create a new one in the conversation, or lets you continue without. You can also ask Chat to create a credential or to update one you own; it opens the credential form in the conversation. The model sees the credential's name and type, never its values, for credentials you own and ones shared with you. LLM and Agent nodes Chat adds run on the credential and model selected for the chat, shared credentials included; when Chat edits a workflow, its existing LLM and Agent nodes keep their credential and model. See [AI Assistant › Credentials](../reference/ai-assistant.md#credentials)
- **Dashboards** – Ask which [dashboards](./dashboard-tab.md) you have, what is on one, or which dashboard a workflow is on, ask Chat to create a dashboard and build its widgets (several at once, in parallel), rename a dashboard, change several widgets in one message, add a new widget to a dashboard (it puts an empty widget there, then builds and tests its workflow), put an existing workflow on a dashboard as a widget, rename or delete a widget, or tidy a dashboard's layout. Heym Work shows these dashboards as its pages. See [Dashboard › From Chat and MCP](./dashboard-tab.md#from-chat-and-mcp)
- **Data tables** – When a workflow Chat creates or edits stores records, Chat asks which [data table](./datatable-tab.md) to use or offers to create one with the columns the workflow needs. It can also inspect rows, add or remove columns, and insert, update or delete rows directly on tables you own or can write. Give it a table name or DataTable link. Column removal and clearing all rows ask for confirmation; adding columns preserves existing data. See [AI Assistant › Data tables](../reference/ai-assistant.md#data-tables)
- **Agent memory** – Ask Chat to add notes, facts or a document to an agent's memory, such as "add these product facts to the support agent's memory". The agent's own model extracts entities and relationships into its [persistent memory graph](../reference/agent-persistent-memory.md#from-chat-and-mcp), at most 24,000 characters per insert. If you ask without giving the text, Chat asks for it in a free-text question. If the agent's persistent memory is off, the insert turns it on as a normal save
- **Knowledge bases** – Ask a question your documents answer, such as "what does our refund policy say about digital goods?", and Chat searches the [vector stores](./vectorstores-tab.md) whose name or description fits before it runs a workflow, then answers from the matching passages and names the documents it used. It searches the stores you own and the ones shared with you directly or through a team, the same way the Vector Stores tab's search does. You can also ask which knowledge bases you have or which documents are in one. A good description on each store helps Chat pick the right one. See [Vector Stores › From Chat and MCP](./vectorstores-tab.md#from-chat-and-mcp)
- **Streaming responses** – See the model's output as it streams. While the model writes a step, the turn says what it is preparing; while it writes a workflow, it names the workflow and the nodes written so far, for example `Writing "Lead intake" · 3 nodes (start, Qualify, Save lead)`
- **Live step progress** – A step that runs a workflow shows the node that is running under its row, such as `Running node Qualify`, until the step finishes
- **Stop response** – Interrupt the current streaming answer at any time; stopping also clears queued messages for that conversation
- **After a restart** – When the server restarts while a reply is running, for example during an update, the reply goes on once Heym is back, usually within half a minute. The open conversation shows *Reconnecting* meanwhile, then a line reading *Recovered after a restart, continuing from here*, and queued messages follow as usual. Steps that finished before the restart are not run again. When a step was cut off in the middle, such as a workflow test run, the model is told that its result is unknown, so it checks before it repeats anything. Chat and Spaces in Heym Work do the same
- **Markdown rendering** – Responses support markdown formatting, including inline images
- **Image display** – Images embedded in responses (e.g. from LLM image generation) appear inline; click any image to view it fullscreen. Press **Esc** or the back button (mobile) to close the fullscreen view
- **Message times** – Under each message is the time you sent it or the answer arrived, in your browser's time zone and language, such as `14:32`, `Yesterday 14:32` or `Nov 27 14:32`. An answer also shows how long it took after your message, such as `14:33 · 48s`. Hover a time to see the full date with seconds and time zone. Heym Work's Chat shows the same times
- **Message actions** – Under each message, on the line of its time, are **Read aloud** (see [Chat Voice](../reference/chat-voice.md)), **Copy** and, on your own messages, the pencil for editing. Heym Work's Chat has the same line
- **Copy a code block** – Every code block in a message has its own copy button in the corner, which copies only that block
- **Follow the reply or stay where you are** – A conversation opens at its latest message and follows a streaming reply only while you are at its end. Scroll up to read something earlier and the conversation stays where you left it, however much the reply writes meanwhile. A round arrow at the bottom then takes you back to the latest message and follows the reply again. Sending a message takes you to the end, except a message that waits in the queue. The canvas [AI Assistant](../reference/ai-assistant.md#using-the-chat) and Heym Work's Chat work the same way
- **Coming back to the tab** – When you return to the browser tab, Chat reads the open conversation again in the background. If messages arrived while you were away, for example because you went on writing on your phone, the conversation stays where you left it and the round arrow gets a purple dot. Click it to go to the latest message. Chat and Spaces in Heym Work do the same
- **Annotate messages** – Select text in any message and click **Annotate** to write a note about that passage, then press **Enter** or **Add**. The passage and your note join a list above the message box; annotate as many passages as you need, from one message or several. Click a note in the list to change it, or the X to remove it. Your next message carries them all, each passage with your note, so the model knows which part you mean. Type your message and send, or send the annotations on their own. The sent message shows the passages above your text, and editing it later keeps them. The canvas AI Assistant and Heym Work's Chat annotate the same way
- **Resize a message** – Drag the free edge of a bubble to make it wider or narrower: the right edge of an answer, the left edge of your own message. Wide tables and code then fit without scrolling sideways. Double-click the edge to reset it. With the keyboard, focus the edge and press the left or right arrow key, or **Home** to reset. The width lasts until you reload the page
- **Edit and resend** – Click the pencil under one of your messages to edit it in place. **Save and send** (or **Enter**) removes that message and every message after it, then sends the edited text with the model selected above, so the conversation continues as if the later turns never happened. Context chips and the attached files stay with the message. Press **Esc** or **Cancel** to keep the conversation as it is. Editing waits until a running reply finishes or is stopped. Anything the removed turns already did, such as a saved workflow, stays as it is
- **Regenerate a reply** – Click **Regenerate** under the latest reply to answer the same message again with the model selected above. The earlier answer stays: the arrows beside **Regenerate** switch between versions (`2 / 3`), and your next message continues from the version shown. Once you send it, the versions of that reply stay as they are. A reply that already took actions, such as running or saving a workflow, changing a board or a data table, or saving memory, never takes them again: Regenerate first lists those actions and asks, and the new answer only gets tools that read. To run something again, ask for it in a new message. Regenerate waits until a running reply finishes or is stopped; stopping a regenerated reply keeps what it wrote as a version
- **Suggested next message** – When a reply finishes, the empty message field shows a likely next message in grey, written in the language of your messages. A reply that finished in the background has one ready when you open the conversation: Heym asks once per reply and keeps the suggestion with it. Press **Tab** (or click the **Tab** label) to put it in the field, where you can change it before you press **Enter**; press **Esc** to dismiss it. Typing something else hides it. Nothing is sent on its own, and no suggestion appears after a questions card, an error or a stopped reply. Each suggestion is one short call to the model selected above and shows in [Traces](./traces-tab.md) as **Chat Suggestion**
- **Clear chat** – Start a new conversation
- **Conversation titles** – A new conversation is named after what your first message asks for, as a short task in the language you wrote it in, whatever language your browser or interface uses: "Can you turn these receipts into an expense report for my Berlin trip?" becomes "Create a Berlin trip expense report", and the same request in Turkish gets a Turkish title. The start of the message shows as the title until the model's title arrives, usually within a few seconds. Technical prefixes such as `READ ONLY` or `DEBUG` never reach the title. A title you renamed yourself is never replaced. Hover a conversation in the list to slide a long title along and read it to the end
- **Delete a conversation** – Deleting removes its messages, queued messages and the files in its working folder. A reply that is still running stops first, together with a workflow test run it started. Workflows, eval suites, dashboards and Drive files it saved stay, and finished runs stay in run history
- **Voice input** – Use the microphone button for speech-to-text (browser-supported). When recording stops, Heym can lightly clean up the transcript before you send it
- **Scheduled workflows** – Ask when cron workflows run (today, this week, this month, or a custom date range). The assistant uses the same schedule data as the [Scheduled](./scheduled-tab.md) tab and can limit results to workflows you own or include those shared with you
- **Workflow run history** – Ask about one workflow ("how many times did the daily report run?", "did it fail?", "when did it last run?"). Chat looks the workflow up by its ID and answers from its run count, status breakdown, first and last run time, and average duration. Ask why a run failed or what it returned and Chat then opens that single run to read its inputs, outputs, and per-node errors
- **Workflow edit history** – Ask who changed a workflow last, when, how many times it was edited, or what the comments on its versions say. Chat reads the workflow's [Edit History](../reference/edit-history.md); it never writes a comment itself
- **Where runs fail and why they are slow** – Ask where your workflows fail or why they are slow and Chat names the workflows that ran most, failed most and are slowest, and the node types that take the most time (average per call and total), fail most and run most, the same numbers as the [Analytics](./analytics-tab.md) tab. Node types are counted for runs from the release that added node analytics. Ask about the last hour, 3 or 6 hours, 24 hours, 7 or 30 days, or all time; the hour windows start on the hour, so "the last hour" at 15:20 covers 14:00 until now.
- **LLM calls, tokens and cost** – Ask what your LLM calls cost or used ("how much did we spend today?", "which model costs the most this month?", "what did Chat cost this week?"). Chat answers with the numbers of the [Traces](./traces-tab.md) page and picks the time range and filters from your question. See [Asking About LLM Spend](#asking-about-llm-spend)
- **Live run status** – Ask what is running right now and Chat answers with the count, the workflow names, how long each run has been going, which node it is on, and a link straight to the live run
- **Run context chips** – **Ask AI** in [Execution History](../reference/execution-history.md#ask-ai) opens a new conversation with the selected workflow run attached as chips. See [Asking About a Run](#asking-about-a-run)
- **Files** – Attach up to 10 files at once: PDFs, spreadsheets, DOCX, CSV or JSON files, images, or plain text files of any name. You can also name a file already in Drive. Each file is stored in your [Drive](../reference/drive.md) and Chat opens it in an isolated sandbox: it inspects the structure first and reads only the part your question needs, so large files never fill the context. Chat also makes files for you (PDF, Word, Excel, CSV) and reads web pages you give it. See [Working with Files](#working-with-files)
- **Websites** – Ask Chat to use a public website: open a page, scroll, search, fill in a form, take a screenshot, or download an image or a file to Drive. The browser shows under the running step with a pointer, so you see where it clicks. A browser agent does the same on a website where you have an account. See [Using a Website](#using-a-website)

## Using Chat from an MCP Client

The Chat engine can also be reached from outside the browser. Turn on the **Heym Agent** in the [MCP / A2A tab](./mcp-tab.md) and MCP clients (Claude, Cursor, and anything else that speaks MCP) get a single `heym_chat` tool that runs this same engine with all of its capabilities. Tick **Enable A2A** as well and other agents can send it tasks over [A2A](../reference/a2a.md); those conversations show a network icon in the list. A workflow can send this engine a message too, through the [Heym node](../nodes/heym-node.md)'s **Send Chat Message** operation; those conversations show a workflow icon.

Those conversations land in this tab's history, marked with a plug icon in the conversation list. Open one to read what the client asked, see the tool cards it triggered, and continue the thread yourself. When the client passes your own words with `user_request`, the conversation is named after them; otherwise after the client's instruction. Heym records whether Claude or ChatGPT started it when the client says so, and Heym Work's Chat shows that next to the title. Answering a clarification question works the same way whether the turn started here or from an MCP client.

Over MCP, Chat asks which credential a workflow should use as a question in the result. To create or update a credential it opens Heym's credential form on a Heym page in your browser, so the value never passes through the MCP client. See [MCP tab › Credentials](./mcp-tab.md#credentials).

Data tables work over MCP too: Chat can edit columns and rows directly, create tables and wire them into workflows. Table questions and deletion confirmations arrive as text in the result; answer with the same `conversation_id`.

Knowledge bases work over MCP too: ask `heym_chat` a question your documents answer, and it searches the matching knowledge bases and replies with the answer and its source documents.

Agent memory works over MCP too. When the text to insert is missing, a client that supports MCP form elicitation asks for it in a free-text field; other clients get the question in the result. See [MCP tab › Agent memory](./mcp-tab.md#agent-memory).

## Context Limit

The chat keeps up to 25 recent messages in context. Older messages are trimmed to stay within model limits.

## Creating Workflows

When you ask Chat to create, build, generate, or set up a workflow, it saves a new workflow with a generated name and description, then tests it in the same turn:

1. **Save:** Chat saves the complete workflow. The response shows a read-only canvas preview of its nodes and edges, plus an **Open workflow** link that opens the editor in a new browser tab.
2. **Test:** Chat runs the saved workflow with realistic sample inputs and reads the run report: the status, each node's result and the outputs.
3. **Fix:** When the run failed or returned the wrong thing, Chat changes only the parts the report shows are wrong and runs again.
4. **Finish:** When the latest run of the latest save passes, Chat ends the turn with one sentence on what the workflow now does.

Each step appears as a row in the conversation: **Saving the workflow**, **Testing the workflow · attempt 1/5**, and **Finishing** with the result **Verified**. Before the save, the turn shows the workflow being written, with its name and the nodes written so far; during a test run, the step row shows the node that is running.

- Test runs are real runs. Their side effects happen, and they appear in the workflow's run history like any other run.
- A turn has at most five test runs. When they are used up, Chat stops and tells you what still fails and what it would change next.
- Saves take the editor's path: a change to the graph keeps the previous graph in the workflow's Edit History.
- When Chat needs something from you, such as a credential, a data table or a decision, it asks and pauses. The turn continues after you answer.

Follow-up feedback in the same chat changes that workflow instead of creating another one. For example, after Chat creates a workflow you can say "add an approval step" or "change the output format", and Chat saves, tests and fixes it again. Chat can also change an existing workflow you name, as long as you can edit it.

Chat edits an existing workflow in parts. It sends only the fields, nodes and connections that change, often several in one save, and everything else stays exactly as it was. A small change to a workflow with hundreds of nodes or a very long prompt therefore takes seconds. The step row reads **Editing the workflow** and names how many changes were saved. When a workflow is too large to read at once, Chat reads its outline first and then only the nodes it needs. Chat with Heym, Heym Work and the `heym_chat` MCP tool work the same way.

In a new conversation Chat looks for a workflow of yours with the same name before it creates one. When that workflow does the same job, Chat updates it and tells you, and Edit History keeps the version before. When it is not clear, Chat asks. To get a second workflow anyway, ask for a separate one.

This is best for requests where you want the work done as a reusable automation, not just a one-off answer.

## Doing Something Once

Not every job needs a workflow that stays. For "send this summary to #sales", "email the report to my manager" or "add this row to the sheet", Chat does the job once:

1. **Ask:** Chat says what it will send or change, where and to whom. Then it asks whether to run it once in a temporary workflow or to build a workflow you can keep, which credential to use, and what is missing, such as the recipient. You can create a new credential right there. When your message already says it is for one time, Chat leaves the first question out.
2. **Run:** After your answer Chat runs the job. The step row reads **Running once · attempt 1/5**.
3. **Fix:** When a step fails, Chat fixes it and tries again, at most five times in a turn. A step that already worked, such as the first of two messages, is not run again.
4. **Done:** When the job worked, Chat says what it did. It does not run it again, and another job needs a new answer from you.

The temporary workflow is deleted after the run and never appears in your workflow list. The run stays in [All History](../reference/execution-history.md#one-time-runs).

- When you added something during the conversation only for this job or for a test, such as a credential, a data table, a global variable or a file, Chat asks whether to delete it too. Pick what should go, or keep all of them. Chat can only delete what is yours and was added during this conversation.
- When the job waits for a person, for example at an [Approval](../nodes/approval-node.md) step, its temporary workflow stays until the answer is in.
- When a restart or **Stop** cuts a run off, Chat cannot know whether it was sent. It tells you and asks before it runs the job again.
- The same goes for a step that failed without a clear answer, such as a mail server that stopped responding or an agent that stopped halfway. Chat tells you what may have been sent and asks before it tries again.
- When the job uses a model, such as an Agent node that writes the text, its tokens and cost stay in [Traces](./traces-tab.md) after the temporary workflow is deleted.
- A job that repeats, runs on a schedule or waits for an event is a workflow. See [Creating Workflows](#creating-workflows).

### Sending a Result

When Chat made something people send on, such as a PDF, a report or a spreadsheet, it offers once below the reply to send it, for example by email or to Slack. Choose a way and Chat asks for the account and the recipient, then sends it once. After a "no" Chat does not offer it again in that conversation.

## Organizing Workflows in Folders

Ask Chat to arrange your workflows in the folders of the [Workflows tab](./workflows-tab.md#folders). Heym Work shows the same folders on Home.

- "Create a Reports folder and move my weekly and monthly report workflows into it"
- "Rename the Reports folder to Finance reports"
- "Move the Finance reports folder into Finance"
- "Which folder is the invoice workflow in?"
- "Take the lead scorer out of its folder"

When a folder with that name is already in the same place, Chat uses it instead of making a second one. A workflow someone shared with you can go in your folder too; its owner's folders stay as they are.

Deleting a folder deletes your workflows inside it and the folders in it, as **Delete** on the Workflows tab does:

- A folder without workflows goes as soon as you ask.
- When there are workflows inside, Chat asks first. The question names every workflow that would be deleted, where they are used and who they are shared with. Pick the folder to confirm. If its contents change before you answer, Chat asks again.
- Workflows that others shared with you are never deleted. They leave the folder and stay in your list.
- Chat keeps the whole folder when one of the workflows has a run that is still going, queued or waiting for a review.
- Delete a folder with more than 20 workflows on the Workflows tab.

To keep the workflows, say so: "delete the Old folder but keep its workflows". Chat moves them out first.

## Cleaning Up Copies

Ask Chat to remove workflows or [Drive](./drive-tab.md) files you no longer need, such as "delete the test copies of the weekly report". When a request is done and leaves a replaced version or a test file behind, Chat also offers to remove it.

Chat always asks first, also when the deletion was your idea:

1. Under its reply Chat lists what it would delete. Each workflow shows its last update, whether its trigger is on, where it is used (other workflows, dashboards, boards, alerts) and who it is shared with. Each file shows its size, date and shares.
2. Pick what should go, or **Keep all of them**, and send your answer.
3. Chat deletes only what you picked, says what it deleted, and continues with the version that stays.

- Deletion is permanent, like **Delete** on the Workflows and Drive tabs. A workflow's run history and Edit History go with it.
- You can delete only what you own. In a conversation shared with a team, the owner of an item has to confirm it.
- A workflow with a run that is still going, queued or waiting for a review is not deleted. Chat says so and deletes the rest.
- Your answer counts for the question right above it. If you write about something else first, Chat asks again.
- The card of a deleted workflow stays in the conversation, but its link no longer opens.

## Working with Files

Drop files on the composer, paste them (a screenshot, or files copied from your file manager), or pick several with the paperclip. One message carries up to 10 files, and each one shows as a chip while it uploads; remove one with its **×**.

Documents (PDF, XLSX, XLS, CSV, TSV, DOCX, JSON, TXT, MD), images (PNG, JPG, GIF, WebP) and plain text files of any name go to your Drive with the source **Chat**, and the message carries only each file's name and id. A plain text file is anything that reads as UTF-8 text, such as `notes`, `Makefile` or `todo.list`. Code files (PY, TS, JS, HTML, XML, YAML, LOG) are read into the message. Chat reads an image's text with OCR in the sandbox, and the model you picked looks at a picture that has no text to read. Skill zips are attached as before: a zip with a `SKILL.md` becomes a skill on an agent with every file in its folder, including Python, templates and images.

When a message carries a skill and asks to use it, Chat runs that skill for the request: it puts the skill on a Request → Agent → Result workflow, runs it with your request and answers with what the skill produced, file links included. It does not build another workflow around the skill or instead of it, and it cannot add or remove steps in that turn; it may only change the skill workflow's settings. When you name something to read first, such as a website, Chat reads it with `load_url` before the skill runs, and falls back to one of your workflows that loads web pages when it cannot. A workflow made for another job, such as Skill Discover, does not count even if it reads pages. When neither reads the page, Chat says so and asks you to paste the page text, attach it, or let it build a page loader; it does not stand in for the page with the documentation. A page loader only reads pages: Text Input, HTTP, Playwright steps (no custom code or AI step), Crawler, Set, Variable, Loop, Merge, Condition and Output nodes. These rules hold for the rest of that chat, not only the message that carried the skill: Chat builds no other workflow there and does not run its own Python (`run_python`) or make files itself (`create_file`), so the skill makes the files. To build something else, start a new chat. When the skill cannot run in Heym as written (it expects a shell, Node.js, npm or LibreOffice, or a library the sandbox lacks), Chat converts the skill itself and runs it again: it adds a Python `main.py` that writes nothing for an empty request, and rewrites `SKILL.md` without the steps Heym's sandbox cannot run. If it still fails, Chat says what failed. A file that cannot be attached is listed by name, and the other files still go with the message.

Chat answers file questions with [File Analysis](../reference/file-analysis.md): it calls `inspect_file` for the type, structure and a short sample, then `run_python` for the specific operation, such as "take the Total field on the Summary sheet and add the value from the last page". Results come back as tables or short extracts.

Ask for a file and Chat makes it with `create_file`: "turn these two photos into one PDF", "put this table in Excel", "write the summary as a Word document". It writes PDF, DOCX, XLSX, CSV, Markdown, HTML and text files, saves them to Drive with the source **Chat**, and answers with the link. Give Chat a web address and it reads the page with `load_url`, so "summarize this article" or "turn this page into a PDF" works without copying text. See [File Analysis](../reference/file-analysis.md#making-files) for the formats and the safety rules.

To make a picture, pick an image model for the chat, such as Gemini Nano Banana, and describe it: "a red bicycle leaning on a white wall". Your next message changes the picture shown last ("make it blue"), and an attached photo is changed the same way. A model that does not make pictures says so. See [Making pictures](../reference/file-analysis.md#making-pictures).

Each conversation keeps a working folder, so follow-ups reuse what was already read and computed. It is deleted when you delete the conversation, when you ask Chat to clear it, or after 30 days without use.

When you ask Chat to build a workflow around a file, it inspects the real file first so the workflow uses the right sheet, column and page names, then tests the workflow with that file.

## Using a Website

"Open example.com, scroll down and send me a screenshot" starts a browser that Chat works with step by step, using the model you picked. The step shows what the browser does: its address, a new picture about once a second, and a pointer with a ring on every click. The button in the corner of the view shows it over the whole screen. The view closes with the browser; screenshots stay in the reply and in your Drive.

"Find the images on this page and download the first one" works the same way: Chat lists the images, saves the one you asked for to Drive and links it in the reply, without building a workflow. It saves only what you ask for, and never programs or installers.

When a website offers tools for AI agents (WebMCP), such as a product search, the browser can use them instead of clicking through the page, and it can search the whole text of a long page. It decides this by itself. See [Finding things on a website](../reference/file-analysis.md#finding-things-on-a-website).

Chat fills in ordinary forms and asks you before it sends one. To let it go on by itself, turn on **Auto-approve** above the picture, or say in your message that you do not want to be asked; see [Letting it go on without asking](../reference/file-analysis.md#letting-it-go-on-without-asking). When a page needs a password, a one-time code or card details, the browser pauses and you type them into a form in Heym: they go straight into the page, and no AI model sees them. It does not solve CAPTCHAs, and it starts every task signed out. Private and internal addresses are refused. To only read a page, Chat uses `load_url`, which is faster. See [Using a website](../reference/file-analysis.md#using-a-website) for the limits and the safety rules.

For a website where you have an account, say "I want to start a browser agent". When you ask for a bot, such as "set me up a LinkedIn bot", Chat first asks whether it should do tasks on the internet for you, which is a browser agent, or run by itself, which is a workflow. For a browser agent, Chat shows how to copy your cookies from your own browser, step by step with pictures, and opens a form for them and the website's address. From then on, a message such as "@Shop Bot, download last month's invoice" works there signed in as you. Neither value goes to an AI model. Save a password or other values in the agent's [vault](../reference/file-analysis.md#the-vault-of-a-browser-agent), and it fills them in without asking you. See [Browser agents](../reference/file-analysis.md#browser-agents).

## Managing Kanban Tasks

Ask Chat in ordinary language, for example, “Add a task called Fix login bug”,
“Assign the NDA card to Ada, due Friday, high priority”, “Move it to Review”, “Comment on
the NDA card that the signed copy is in Drive” or “What is overdue on the Legal board?”
You can include a description in the same request. Comments are posted as you; one on a
card waiting at the planning step answers its agent's questions and lets it move on. Chat
creates a card in the selected board's first column unless you name a column, and it
never approves a review by moving a card.

If your workspace has several boards and you do not identify one, Chat pauses with a
single-choice board picker. Select a board to finish creating the card. No slash command
or special message format is required.

## Asking About Heym Work

When [Heym Work](../reference/heym-work.md) is connected, Chat can answer from it as you. Ask in
ordinary language, for example “How many flows do I have, and how did they last run?”,
“What is in my world's Orders corner?”, “How many skills do I have, and which are shared with
me?”, “What did my last Discover search find?” or “Start a Discover search for a skill that
reads invoices”.

| You ask about | Chat answers with |
|---------------|-------------------|
| **World** | The corners of your industry world, with the data table or workflows behind each. For the rows in a corner's table, Chat reads that [data table](./datatable-tab.md) in Heym, so Heym checks your access to it again. |
| **Flows** | How many flows you have (all of them count as active, since each one's trigger is live), each flow's trigger, steps and last run. For a flow running right now, Chat asks [what is running](#asking-what-is-running). |
| **Skills** | How many skills you have, how many are yours and how many are shared with you, the count per folder, and one skill's details: its `SKILL.md`, its files and what Discover said about it. |
| **Discover** | Your recent searches and what each found, and a new search from a link or a description. A search runs in the background in Heym Work; ask about it again to read its results, and import a result on Heym Work's Discover screen. |
| **Drive folders** | The folders in Heym Work's Drive and how many files each holds. Chat also creates, renames, moves and deletes them and puts your files in them, for example “create a Contracts folder and move my PDFs into it”. When a folder with files is deleted, Chat asks first; the files stay in Drive. |
| **Documentation** | Heym Work's own articles, with links into Heym Work. |

Heym Work applies your Heym Work role, the same as on its screens: a Viewer can ask about the
world, the documentation and which Drive folders there are. Flows, Skills, Discover and changes to
Drive folders need an Editor or an Owner. Someone
who is not a Heym Work member, or an install whose license is not active, can only search Heym
Work's documentation. A deactivated Heym account gets nothing. If Heym Work does not answer,
Chat says so instead of guessing.

## Asking What Is Running

Ask in ordinary language — "what is running?", "how many workflows are active right now?",
"which node is the nightly report on?" — and Chat reports the live picture:

- **How many** executions are in progress, split into running and awaiting human review
- **Which workflows** they belong to, by name
- **How long** each run has been going (for example `1m 35s`, `3h 25m`)
- **Which node** is executing right now, by its canvas label, plus the last node that finished
- **A link** to each live run, which opens the canvas with that execution replaying

Runs paused for a [Human-in-the-Loop](../reference/human-in-the-loop.md) or Codex review are reported as
waiting for you, not as running. This is the same data as the active-runs badge in the header,
so Chat and the badge never disagree. For runs that already finished, ask for recent executions
instead — that reads [Execution History](../reference/execution-history.md).

## Asking About a Run

Select a workflow run in [Execution History](../reference/execution-history.md#ask-ai), from the editor or from All History, and click **Ask AI** next to the dialog title. Chat opens a new conversation with two chips above the message box:

- **Workflow:** the workflow's name
- **Execution:** the first characters of the selected run's id

Remove a chip with its **×** to leave it out. Then ask your question, for example "why did this run take so long?", "what failed here?" or "can you fix it?". The remaining chips are attached to that message with the full ids, so Chat reads the run's inputs, outputs and per-node trace directly instead of searching for the workflow. To fix the workflow, Chat saves, test-runs and verifies the change as described in [Creating Workflows](#creating-workflows).

The sent message shows the chips under your question. They belong to that message only; follow-up questions in the same conversation keep the context from the history.

## Asking About LLM Spend

Chat reads the same numbers as the stats header of the [Traces](./traces-tab.md) page: calls, tokens, USD cost, average latency and error rate, with the cost by model, by source and over time. It only reads; nothing changes.

Name a period or a filter in your question and Chat applies it:

| You can name | Examples |
|--------------|----------|
| **Time range** | the last 1, 3, 6 or 24 hours, 7 or 30 days, or all time. "Today" is the last 24 hours. Without a period, Chat uses the last 7 days, like the page |
| **Source** | workflow runs, Chat, the AI Assistant, Evals and the other sources of the page |
| **Credential** | "what did the production key cost this month?" |
| **Workflow** | "what does the invoice workflow cost per week?" counts that workflow's own runs |
| **Model** | "how many tokens did we use on this model today?" |
| **Search** | text in the model, node, workflow or credential name, or in the request and response |

The numbers cover your own LLM calls, as on the page. The reply Chat is writing is not in them yet, because its trace is saved when it finishes. Models without a price in the [LLM Cost Table](./datatable-tab.md#llm-cost-table-system-table) are named, because their cost is missing from the total.

The same questions work in Slack, through the [Heym node](../nodes/heym-node.md), and from MCP clients through `heym_chat`.

## Asking About Alerts

Chat can answer questions about the [alerts](./alerts-tab.md) you have defined:

- **What exists** — "what alerts do I have?", "is there an alert on the invoice workflow?",
  "which alerts are firing right now?"
- **How one is set up** — "what is the threshold on the cost alert?", "how is that configured?"
- **Why and when it fired** — "why did the cost alert fire?", "when did this last trigger?"

For a "why did it fire" question, Chat reads the firing record and quotes the actual observed
value, the threshold, and the exact window that was evaluated, plus the contributing detail:
failing execution ids and error messages for error alerts, per-model spend for cost alerts, or
the trigger-source breakdown for execution-count alerts. It reports what was true when the alert
fired rather than recomputing the window, because the window has passed and a fresh calculation
can give a different answer.

A cost alert measures the workflows in its scope, not Chat or other calls outside a workflow. For
your total spend Chat reads the Traces numbers instead, see
[Asking About LLM Spend](#asking-about-llm-spend).

## Working with Evals

Chat can create, change and run the suites in [Evals](./evals-tab.md), both prompt suites and agent suites:

- **Prompt suite**: "make a prompt suite for my support reply prompt with 8 test cases and compare gpt-4o with gpt-4.1-mini". Chat writes the test cases with their expected answers, picks a scoring method and saves the suite.
  - Before it creates the suite, it settles which LLM credential and models to use. With exactly one LLM credential it uses that one and says so; otherwise it asks.
  - For LLM-as-Judge scoring, it also asks whether a separate judge should score the answers.
- **Agent suite**: "check that my support agent always searches the docs and never sends email". Chat finds the agent and saves the tool checks and thresholds. When you ask, it runs the workflow, writing a different input for each run.
  - Agent suite runs are real workflow runs, so their side effects happen. Chat says how many runs it starts.
- **Baseline**: Chat can work with an agent's baseline in three ways:
  - Report it from the agent's latest runs.
  - Build it from runs it starts ("run it 5 times and use that as the baseline").
  - Store numbers you give it ("set the baseline to 3 seconds p95 and $0.01 per run").
- **Runs**: Chat waits up to a minute for a run, then reports the result:
  - For a prompt suite: each model's pass count and the cases that failed.
  - For an agent suite: the pass rate, the failed checks and the drift from the baseline.
  - A longer run keeps going in Evals; ask Chat to check it again.

After Chat creates or changes a suite, the reply shows a card with the suite's name, its type and an **Open in Evals** button, like the card of a saved workflow. Over MCP, the `heym_chat` result lists the link of every suite saved in that call.

The same works from an MCP client through `heym_chat` (see [Using Chat from an MCP Client](#using-chat-from-an-mcp-client)). The eval tools stay inside `heym_chat`; MCP clients do not see them as separate tools.

The editor's AI Assistant does not create suites.

## User Rules

[User Rules](../reference/user-settings.md) (configured in Settings) are automatically injected into every Chat conversation as system-level instructions. Set them once to apply persistent preferences to all chat requests.

They are also Chat's memory. Ask Chat to remember something, or state a lasting preference or decision, and it adds one line to your User Rules. Ask it to forget or change something and it rewrites them. Each save shows as a tool row in the conversation, and credentials are never saved. See [User Rules as memory](../reference/user-settings.md#user-rules-as-memory).

## Related

- [MCP / A2A Tab](./mcp-tab.md) – Expose this engine to MCP clients as the `heym_chat` tool
- [A2A](../reference/a2a.md) – Let other agents send this engine tasks
- [Settings](../reference/user-settings.md) – Set User Rules applied to all chat requests
- [Credentials Tab](./credentials-tab.md) – Add and manage API keys
- [Variables Tab](./global-variables-tab.md) – Global variables available to Chat
- [Node Types](../reference/node-types.md) – LLM and Agent nodes for workflows
- [Agent Node](../nodes/agent-node.md) – AI Agent with tool calling
- [File Analysis](../reference/file-analysis.md) – How Chat and workflows open large files in an isolated sandbox
- [AI Assistant](../reference/ai-assistant.md) – Editor assistant powered by the same workflow builder DSL
- [Execution History](../reference/execution-history.md) – View past runs (History button in header)
- [Scheduled Tab](./scheduled-tab.md) – Calendar of upcoming cron runs (same data Chat can summarize)
- [Alerts Tab](./alerts-tab.md) – Threshold alerts Chat can list and explain
- [Contextual Showcase](../reference/contextual-showcase.md) – Compact in-app orientation for this page
- [Chat Voice (TTS & STT)](../reference/chat-voice.md) – Read messages aloud and talk hands-free, with the built-in voice or ElevenLabs

## Tool calls and context size

Each time the assistant invokes a tool (running a workflow, listing executions, building a new workflow), a collapsible card appears in the conversation. The card auto-expands while the tool runs, showing the exact arguments. When the tool finishes, the card collapses to a one-line summary with the elapsed time. Click any card to re-expand the arguments and the response summary.

A small ring badge below the input shows the current context usage as a percentage of the model's window (e.g. `12% · ~9.2k`). Hover the badge to see a breakdown: system prompt, AGENTS.md, workflows block, user rules, history, and your draft input. When usage crosses 80% the ring turns amber; at 95% it turns red.

If usage gets close to the limit, Heym automatically compresses older messages into a short summary using the same mechanism agent nodes use. A "Context compressed" card appears inline to show what happened. While the window still has room, Heym waits until compressing frees at least 5% of it.

## OpenCode Go models

With a Custom credential that points at the OpenCode Go gateway (`opencode.ai`), Chat, [Chat with Heym](../reference/chat-with-heym.md), the `heym_chat` MCP tool and the [AI Assistant](../reference/ai-assistant.md) call each model on the API the gateway serves it on: GPT and Grok on Responses, Claude and MiniMax M2.7 on Anthropic Messages, Gemini on Google's `generateContent`, everything else on Chat Completions. Models on Anthropic Messages and `generateContent` arrive as one complete reply instead of streaming word by word. Older messages are not compressed automatically for models on the first three APIs.
