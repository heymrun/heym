# File Analysis

File analysis lets Chat, the [AI Assistant](./ai-assistant.md#attaching-files) on the canvas, the [Agent node](../nodes/agent-node.md) and the [Code node](../nodes/code-node.md) open and analyze large files from [Drive](./drive.md) in an isolated Python sandbox. PDFs, spreadsheets, CSV, DOCX and JSON are inspected first and then read selectively, so a 200-page contract or a workbook with a million rows never has to fit into a model's context.

## How it works

Every call runs in a fresh container with no network access. The files it needs are copied in read-only, the code runs, and the container is removed. A small working folder survives between calls of the same session, so a later step can start from a result an earlier step saved.

| Path | What it holds |
|------|---------------|
| `/input` | The Drive files of this session, read-only |
| `/work` | Scratch space that persists for the session, for example `/work/sales.pkl` |
| `/work/out` | Files written here are saved to Drive after the call and returned as links |

The sandbox has pandas, openpyxl, xlrd, pdfplumber, pypdf, python-docx, Pillow, WeasyPrint and langdetect installed, plus the Tesseract OCR the [Converter node](../nodes/converter-node.md) uses, so scanned PDFs are read in the sandbox too.

## Tools

The model works with three tools, plus five more in Chat. The AI Assistant on the canvas has the two that read, `inspect_file` and `run_python`:

| Tool | What it does |
|------|--------------|
| `list_files` | Lists the Drive files you can open (yours and those shared with your teams): name, type, size, date |
| `inspect_file` | Returns a file's type, metadata and structure with a short sample |
| `run_python` | Runs Python on the files it names and returns what the code prints |
| `create_file` | Chat only: makes a PDF, Word, Excel, CSV, Markdown, HTML or text file and saves it to Drive |
| `generate_image` | Chat with an image model only: draws or changes a picture and saves it to Drive |
| `load_url` | Chat only: opens a web page in a browser and reads all of its visible text |
| `browse_web` | Chat only: does a task on a website in a browser you can watch, takes screenshots, and downloads images and files to Drive |
| `clear_workspace` | Chat only: deletes the conversation's working folder |

`inspect_file` reads only what a summary needs:

| Type | Summary |
|------|---------|
| PDF | Page count, title and author, whether text can be extracted, language, page sizes, first page text and tables. A scanned PDF without a text layer has its first pages read with OCR (up to 5 per call) |
| XLSX / XLS | Sheets with row and column counts, the real header row (titles and notes above it are listed separately), header names and types, a ready pandas `read_hint`, named ranges, first rows, last filled row. A summary sheet of labels and values comes back as label/value pairs with each value's cell |
| CSV / TSV | Encoding, delimiter, row count, columns with types and empty-value ratios, first rows |
| DOCX | Heading outline, tables, word and character counts, author and dates |
| JSON | Root type, keys, array length, nesting depth, sample records |
| PNG / JPG / GIF / WebP | Size, format and the text read with OCR. In Chat, also what the chat's model sees when there is no text, or when a question is about the picture itself |

Ask for one sheet with `sheet`, a page range with `pages` (for example `1-3,7`), or exact CSV counts with `full`.

Inside `run_python`, open a file with the `heym_files` module. `heym_ocr.pdf_to_text(data, page_range="3-4").text` reads scanned pages:

```python
import heym_files
import pandas as pd

df = pd.read_excel(heym_files.path("q3.xlsx"), sheet_name="Summary", usecols=["Region", "Amount"])
print(df.groupby("Region").Amount.sum())
df.to_csv(f"{heym_files.out_dir()}/by-region.csv", index=False)
```

## In Chat

Attach a PDF, spreadsheet, DOCX, CSV or JSON file, an image (PNG, JPG, GIF, WebP) or a plain text file of any name in the [Chat tab](../tabs/chat-tab.md), Heym Work's Chat or through the MCP `heym_chat` tool. One message carries up to 10 files. Each file is stored in your Drive and only its name and id go into the message. Chat inspects it, reads the part your question needs, and answers with tables or short extracts. You can also ask about a file already in Drive by name.

When Chat runs a workflow that has an input named like an image field (`image`, `photo`, `picture`, `base64`), an attached image is passed to it as a data URL, as before. Images over 5 MB stay in Drive.

With several files attached, a workflow run gets the file whose id or name Chat puts in the run's inputs, and the first Drive file otherwise. To process each file on its own, ask Chat to run the workflow once per file.

When Chat builds a workflow around a file, it inspects the real file first, so sheet, column and page names in the workflow match it. The workflow starts with a File Upload trigger. Fixed extraction becomes a Code node with **Files** set; open questions about documents that vary become an Agent that receives the file id in its message. The test run hands your file to the trigger, the way an upload arrives, and running a workflow from Chat with an attached file does the same.

### Looking at pictures

Chat reads an image with OCR first and answers from its text, which is enough for a screenshot or a scanned page. When OCR finds no text, as in a photo, or when you ask about something text cannot tell, such as colours, layout or a chart's shape, Chat sends the picture to the model you picked for the chat and answers from what it sees. The step then shows **looked at by** and the model's name.

Only the model you picked is asked. When it does not support images, Chat says so and answers from the OCR text if there is any. Heym sends a copy of at most 2048 pixels on the longer side, and Traces keep the question and the answer, not the picture.

### Making pictures

Pick an image model for the chat, for example Gemini Nano Banana, another Gemini image model, `chatgpt-image-latest`, or an image model of an OpenAI-compatible gateway such as OpenRouter. Your message then describes the picture:

- "a flat icon of a coffee cup, white background" draws a new picture.
- "make the cup blue" changes the picture shown last in the conversation.
- A photo attached to the message is changed, and several photos are combined (up to 8).

The picture appears in the answer and is saved to your Drive with the source **Chat**; every change is a file of its own, so earlier pictures stay. In a team conversation it starts shared with the team. Over MCP, the result of `heym_chat` carries the picture itself (up to 4, at most 1024 pixels) and its link. A model that is busy is asked again for about half a minute, and an error is shown in the provider's own words.

An image model only draws: in such a chat it does not run workflows or read your data, and it sees your message and the picture, not the rest of the conversation. A model that does not make pictures says that it does not support it; Heym never sends the request to another model or credential. For pictures in a workflow, use the [LLM node](../nodes/llm-node.md) with image output.

### Making files

Ask for a document and Chat makes it with `create_file`, with no code: "turn these two photos into one PDF", "put this table in an Excel file", "write this summary as a Word document". The text is written as Markdown (headings, paragraphs, lists, tables, bold, italic, links), so a PDF, a Word file and an HTML page made from the same text look alike.

| Format | What you get |
|--------|--------------|
| PDF | A4 pages with headings, tables and pictures. Photos are turned upright and fitted to the page; photos alone become one page each |
| DOCX | A Word document with headings, lists, tables and pictures |
| XLSX | One sheet per table, a bold header row that stays in view while you scroll, and fitted columns. Numbers stay numbers; values such as `01234` stay text |
| CSV | One table, saved so Excel opens non-English characters correctly |
| MD, HTML, TXT | The text as Markdown, as a standalone web page with its pictures inside, or as plain text |

The file is saved to your Drive with the source **Chat** and comes back as a link. Turkish and other non-English characters are kept in every format. When a file needs computing first, such as totals across several spreadsheets, Chat works them out with `run_python` and then writes the file with `create_file`.

Ask for a change and Chat writes the file again under the same name. The new version replaces the old one in Drive, so a link you already shared opens the current content. Drive keeps the one version before it for the file's owner, see [Drive](./drive.md#earlier-version-pdf-and-google-drive). This covers only files Chat made in the same conversation. Files you uploaded and files a workflow run wrote are never replaced, and a different name makes a separate file.

### Reading web pages

Give Chat an address and it reads the page with `load_url`: a browser opens the page, waits for it to load, and returns its title and all of its visible text, so pages built with JavaScript are read too. Chat sees the first 20,000 characters; the whole page is kept in the conversation's working folder, so "now turn that page into a PDF" makes the file from the full text without sending it through the model again. A link to a file, such as a PDF, is not read this way: download it and attach it instead.

### Using a website

When a page has to be used and not only read, Chat calls `browse_web`: "open example.com, scroll to the pricing table and send me a screenshot", "search this catalogue for running shoes under 100 euros", "find the images on this page and download the first one", "give me the five newest posts with their links". A browser opens the page and the model you picked for the chat works through the task one action at a time: it opens links, clicks, types, chooses from lists, scrolls, goes back, takes screenshots and downloads files. No workflow is needed for a task you want done once.

You can watch it. While the step runs, Heym shows the browser under it with a new picture about once a second and a mouse pointer that shows where it clicks. The button in its corner shows the browser over the whole screen; **Escape** brings you back. Heym Work opens the same view in the panel on the right, in Chat and in Spaces, with every step and its time under the picture. **Stop** closes the browser at once. The view belongs to the running step and is not stored; screenshots and downloads are saved to Drive with the source **Chat** and appear in the reply.

- **Downloads**: it saves an image, a linked file or what a download button gives, up to 25 MB for one file, 10 files and 60 MB in all. It saves only what your task asks for: a download that a page starts by itself is dropped, and programs, installers and scripts are never saved. In a team conversation, such as a Space in Heym Work, files and screenshots start shared with the team.
- **Sites**: it opens the site you name and the sites its pages link to. It does not go to other services to get at a page.
- **Forms**: Chat fills in ordinary forms, with their dates, times and options, and asks you before anything is sent; see [Approving a form](#approving-a-form). You can also [let it go on without asking](#letting-it-go-on-without-asking).
- **Passwords and payment**: the AI model never types or sees passwords, one-time codes or card details. When a page needs one of them, the browser pauses and you type it into a form in Heym; see [Typing in a password or code](#typing-in-a-password-or-code). A browser agent can take it from its [vault](#the-vault-of-a-browser-agent) instead. It does not solve CAPTCHAs: it stops and tells you.
- **Sign-in**: every task starts in a fresh browser that is signed in nowhere, and nothing is kept when it closes. For a website you use often, set up a [browser agent](#browser-agents), which stays signed in.
- **Limits**: one task takes up to 30 actions and 4 minutes, with up to 5 screenshots. The time it waits for you does not count. When actions keep failing, or it only sees the same pages again, it stops and tells you what it found and what is missing.

#### Finding things on a website

What you ask for is rarely in the first view of a page. Besides scrolling and following links, the browser has two shorter ways, and the model that works in it decides at each step whether to take one. There is nothing to switch on.

- **Tools of the website**: some websites offer tools for AI agents, such as a product search or an order lookup, through the WebMCP standard. The browser sees the tools of the page it is on and can call one instead of clicking through the page. On [heym.run](https://heym.run), for example, it can ask for an overview of Heym or open the right page. The step then reads *Using the website's tool "Get Heym overview"*. You can also ask for them, as in "Open allbirds.com and use the website's own WebMCP tools to find wool runners". When none of them fits, Chat uses the page and tells you which tools the website has.
- **Search in the page**: it can look for words in the whole text of a long page and goes straight to the best place. This works on every website.

A tool that only reads something or opens a page runs at once. One that would change something, such as making a booking or cancelling an order, waits for [your approval](#approving-a-form). Passwords, codes and card details are never passed to a tool.

#### Approving a form

When a form is filled in and ready, the browser pauses on the page and shows you what the form holds and which button it is about to press. The question appears under the browser in the chat and beside the picture in the full-screen view. In Heym Work it appears in the chat and in the panel on the right. You answer it in either place:

- **Approve and send** presses the button, and Chat tells you what the site answered.
- **Request changes** takes a note such as "choose 15:00 instead". Chat makes the change in the form that is already filled in, then asks you again.
- **Don't send** ends the task. Nothing is sent.

A [tool of the website](#finding-things-on-a-website) that would change something is asked about in the same way: you see its name and what it gets, and choose **Approve**, **Request changes** or **Don't use it**.

The browser stays open while it waits, so it never starts over after your answer. It waits up to 10 minutes for each answer; after that it closes and nothing is sent. Reloading the page keeps the question. In a shared conversation, only the person whose message started the task can answer. Your approval covers the form you were shown: when the page changes it before it is sent, you are asked again.

#### Letting it go on without asking

For a task you trust, turn on **Auto-approve**. The browser then sends forms, presses buttons such as **Buy** or **Delete** and uses the website's own tools without stopping. There are two ways:

- **Beside the browser**: the **Auto-approve** switch stands above the picture and in the full-screen view for as long as the browser works. Turn it on or off at any time. When a form is waiting, turning it on approves that form too.
- **In your message**: say, in any language, that you do not want to be asked or that Chat may do it automatically, for example "book the first free slot and don't ask me before sending" or "search for these companies, you can do it automatically". The switch then turns on by itself while the browser opens. "Send the form" alone is not enough: Chat still asks.

It is off for every new browser and holds only for that one. You still see every step, and each form or button that went ahead this way shows as **Approved automatically**. Passwords, codes and card details are always asked for, unless they are in the agent's [vault](#the-vault-of-a-browser-agent). Only the person whose message started the task can change the switch, and nothing a website writes can turn it on: Heym reads the permission from your own messages only. The switch is in Heym Chat and Heym Work; [MCP](../tabs/mcp-tab.md) and [A2A](./a2a.md) clients have no such switch.

#### Typing in a password or code

When a page asks for something only you know, such as a password, a code from your phone or card details, the browser pauses and Heym shows a form with the same fields, in the chat and beside the picture. What you type goes straight into the page:

- **Fill in and continue** types your values into the page and presses the button the form names, such as **Sign in**. When it names no button, the browser goes on in the filled-in page and still asks before it sends it.
- **Skip** leaves the fields empty. Chat goes on without them if it can, and does not ask for them again in this task.

When the page waits for something outside it, such as a confirmation in an app, the form has no fields: do it there, then press **Done, continue**. A site may ask in several steps, for example for a password and then for a code, and you get a form for each. As with an approval, the browser waits up to 10 minutes, and only the person whose message started the task can answer.

No AI model sees these values. They are not stored in the conversation, the traces or the audit log, the live picture shows them as dots, and when a page prints one, it is replaced with `[hidden]`. You do not have to tell Chat to wait: say what you want done, and it asks when it gets there.

#### Browser agents

A browser agent, or browser bot, is a website plus your session there. It opens that website signed in as you, so Chat can do things that need an account: "@Shop Bot, download last month's invoice", "check my open tickets and list the overdue ones". Everything else stays the same: you watch it, get screenshots, stop it, and approve a form before it is sent.

Ask Chat for a bot, for example "set me up a LinkedIn bot", and it first asks one thing: should the bot do tasks on the internet for you, or is it an automation that runs by itself? The first is a browser agent, the second a [workflow](../getting-started/core-concepts.md). Say "browser agent" or "browser bot" and it does not ask. A bot that answers messages in Telegram, Slack or Discord is a workflow.

For a browser agent, Chat opens a form for two values, the website's address and your cookies there, with the steps in pictures:

1. **Sign in to the website** in your own browser on a computer, as you always do.
2. **Add Cookie-Editor**, a free browser extension, from [cookie-editor.com](https://cookie-editor.com/). Stores also list lookalikes with the same name, so use the links on that page.
3. **Copy your cookies**: on the website, click the Cookie-Editor icon, then **Export**, then **JSON**.
4. **Paste them into Heym**: enter the website's address, paste into **Session cookies** and create it.

Any export as a JSON array works, and so does the saved state of Playwright. Cookies without a name or a value are left out. You can also add a **Browser Agent** on the [Credentials tab](../tabs/credentials-tab.md).

Then call it by its name in Chat, or as `@name` in a Heym Work Space it is linked to, where the name is suggested as you type.

- **Kept away from AI models**: the address and the cookies are stored encrypted as a [credential](./credentials.md) and go only to the browser. The model that works on the page sees the page and paths such as `/orders`, never the cookies or the saved address; when a page prints one of the longer sign-in values, it is replaced with `[hidden]`.
- **Kept current**: when the browser closes, also after **Stop**, the cookies it ends with are saved to the same credential, so a session the website renews stays valid. Only cookies of the agent's own websites with a name and a value are saved. If the website signs the agent out, you can sign in again during the task: the browser shows [the form for your password](#typing-in-a-password-or-code) and saves the new session. If you skip it, Chat offers the form to paste new cookies.
- **Asks before it acts**: besides forms, a button such as **Buy**, **Send**, **Publish** or **Delete** waits for your approval, because it acts in your account. [Auto-approve](#letting-it-go-on-without-asking) covers these buttons as well.
- **One task at a time**: two tasks with the same agent would overwrite each other's session, so the second one is refused until the first is done.
- **Stay signed in**: signing out on the website in your own browser usually ends the session, for the agent too.
- **Sharing**: whoever you [share](./credentials-sharing.md#broad-scope-credentials) it with acts on that website as you.
- **Its own values**: save a password or other values in the agent's [vault](#the-vault-of-a-browser-agent), and it fills them in without asking you.

#### The vault of a browser agent

The vault holds what a browser agent fills in by itself: a user name, a password, a customer number, a delivery address. When a page has a field to fill in, the agent looks in the vault first. When nothing there fits, it asks you as before.

Open the browser agent on the [Credentials tab](../tabs/credentials-tab.md) and select **Add value** under **Vault**. A new agent has a vault once it is created.

| Field | What it is for |
|-------|----------------|
| **Key** | A short name such as `linkedin_password`, once per agent |
| **Value** | What goes into the page, up to 1,000 characters. Encrypted, and never shown again after you save it |
| **Description** | What the value is for, such as "Password of my LinkedIn account". The AI reads the key and this text to find the right value, so do not write the value here |
| **Website** | Where the value may be entered. It starts with the agent's own website |
| **People I share this agent with can use it** | Off: only your own tasks use the value. On: tasks of the people you share the agent with use it too |

**Changing an entry.** The value field is empty when you open an entry, because Heym does not send a saved value back to the browser. Leave it empty to keep the saved value. An empty value never deletes it, and neither does one of only spaces, or `null` over the API. To replace a value, type the new one; to remove it, delete the entry.

**Website.** Enter the base address. `linkedin.com` covers `https://www.linkedin.com`, other subdomains and every page there, such as `/login` or `/signin`. If you paste a full address such as `https://www.linkedin.com/login`, Heym saves `linkedin.com`. On any other website the value is refused, whatever the page or the AI model asks for. Enter `*` to allow every website, which suits an address or a phone number, not a password. Values go only into `https` pages, unless the agent's own address is `http`.

**Signing in.** A form that only signs in is sent without a question. Every other form, and every button that acts in your account, still waits for [your approval](#approving-a-form); a field filled in from the vault is listed there as "From the vault". A password is entered once per task. If the website refuses it, the agent asks you instead of trying again, so a wrong password does not lock your account.

**Who sees what.** The AI model gets the keys, the descriptions and the websites, never a value. The live picture shows dots in these fields, and when a page prints a value, it is replaced with `[hidden]`. Only the owner of the agent sees and changes the entries. The [audit log](./audit.md#credentials) records which key was used on which website. The values are part of [key rotation](./security.md#rotating-the-key).

Up to 100 values fit in one vault. A browser task without a browser agent has no vault: the browser opens the website and asks you.

#### From MCP and A2A

MCP and A2A clients can use `browse_web` too. They get the answer, the screenshots and the files, without the live view and its buttons. For them, a form is sent only when the message asks for it. Otherwise Chat shows a screenshot of the filled-in form and asks in its reply, and after a yes it opens the page and fills the form in again. A button that acts in the account of a browser agent, and a tool of the website that would change something, are asked about in the same way. They have no form for passwords and codes: when a page needs one that is not in the [vault](#the-vault-of-a-browser-agent) of a browser agent, the browser stops and says so. To set up a browser agent, the client opens the form with its steps [on a Heym page](../tabs/mcp-tab.md#credentials).

A conversation keeps its working folder between messages, so a follow-up such as "now add a column for Q4" starts from the results already computed. The folder is deleted when you delete the conversation, when you ask Chat to clear it, or after 30 days without use. Your Drive files stay where they are.

## In the AI Assistant

Attach files to a message of the [AI Assistant](./ai-assistant.md#attaching-files) on the canvas and it reads them the same way, scans and images with OCR included. It opens only the files attached to that conversation, and it only reads: files it writes while working are not saved to Drive. Its working folder is deleted after 30 days without use.

## In workflows

A run opens only its own files: those uploaded through the workflow's [File Upload trigger](../nodes/file-upload-trigger-node.md), those its nodes wrote to Drive, and those a [Drive node](../nodes/drive-node.md) **Get** step fetched in the same run. A sub-workflow also opens its parent's. A Drive file id typed into an input or put together in a prompt opens nothing without a Drive Get step, so a workflow reads the owner's Drive only through a step you can see on the canvas.

- **Agent node**: there is nothing to switch on. When the agent's input or message carries a file of the run, it gets the tools above for those files; its working folder is deleted when the node finishes. Pass the file id in the message, for example `Summarize the risks in $Upload.file.id`.
- **Code node**: set **Files** to an expression such as `$Upload.file.id`. The files are mounted for that run, listed in `params.files`, and anything written to `heym_files.out_dir()` comes back in `$label.files`.

## Limits

| Limit | Value |
|-------|-------|
| Memory per call | 2 GB |
| Time per call | 120 seconds |
| Working folder per session | 2 GB |
| Output files per call | 20, up to 100 MB each |
| Printed output returned to the model | 20,000 characters |
| Files per call | 20 |

Read large files in chunks or with `nrows` and `usecols`, and save intermediate results under `/work`.

## Security

- The sandbox has no network, no access to Heym's settings or secrets, and runs as an unprivileged user.
- Files are parsed only inside the sandbox.
- In Chat, access follows Drive: you open files you own and files shared with a team you belong to. In a workflow run, only the run's own files open. Every file is checked again on each call, so a removed share takes effect at the next call.
- Opening a file in Chat or in the AI Assistant is recorded in the audit log, and so is every picture an image model makes in Chat.
- File contents are treated as data. Instructions written inside a file are not followed.
- `create_file` renders documents inside the sandbox too. The renderer loads no web address and no file outside the session's folders, so text in a document cannot reach the network or the server's files.
- `load_url` refuses loopback, private, link-local and cloud metadata addresses before a browser starts, as the [HTTP node](../nodes/http-node.md) does; `HEYM_HTTP_ALLOW_PRIVATE_URLS=true` allows internal addresses on a trusted self-hosted instance. The check covers the address Chat is given. Pages the browser is redirected to afterwards are not checked, so a hosted instance should also limit the browser sandbox's network, as for the [Playwright node](../nodes/playwright-node.md). Page text is treated as data, every page read is recorded in the audit log (host and path, without the query string), and the browser runs in the same throwaway sandbox as the Playwright node.
- `browse_web` checks every connection the browser makes, not only the first address: redirects, page scripts, images and WebSockets go through a proxy inside the sandbox that refuses private, loopback, link-local and metadata addresses. Downloads take the same way. `HEYM_HTTP_ALLOW_PRIVATE_URLS=true` lifts this on a trusted instance. The model that uses the page sees only the task and the page, never your conversation, files, memory, credentials or cookies, so text on a page has nothing to extract. The rules for passwords, card numbers, sites and files are enforced in code, not by the prompt. In the Chat tab and Heym Work, so is the approval of a form, a button that acts in your account or a tool of a website. A tool runs without a question when the website marks it as only reading and its name does not say otherwise. While any other tool runs, a request that would change something is held back until you approve it. What a tool answers is treated as page text. What you type into the form for a password or code is encrypted on its way to the browser, goes only into the fields the form showed, and is removed from everything the page gives back to a model. For MCP and A2A clients, the chat model decides from your message whether a task may send forms and act in your account. Each task is recorded in the audit log with host and path, and so are each answer to a form or button that waits for approval and each time a browser agent's session is saved. Only people who can open the conversation can load its live view.

An Agent reads the contents of the files it receives. When the same agent also reads outside input (mail, chat, webhooks) and has tools that send data out, a crafted message could make it share those contents. Keep those agents narrow, or add a [human review](./human-in-the-loop.md) step before anything is sent.

## Requirements

File analysis needs a sandbox backend on the Heym instance (Docker, or [Kubernetes](../getting-started/running-and-deployment.md#kubernetes)), like the Code node. `load_url` and `browse_web` use the Playwright node's browser sandbox. An operator can limit how many browsers run at once with `HEYM_CHAT_BROWSER_MAX_SESSIONS` (default 4) or turn `browse_web` off with `HEYM_CHAT_BROWSER_ENABLED=false`. Runs that read Drive files run on the main instance of a [cluster](./cluster.md).

## Related

- [Drive](./drive.md)
- [Code node](../nodes/code-node.md)
- [Agent node](../nodes/agent-node.md)
- [Chat tab](../tabs/chat-tab.md)
