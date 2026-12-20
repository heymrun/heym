# File Analysis

File analysis lets Chat, the [Agent node](../nodes/agent-node.md) and the [Code node](../nodes/code-node.md) open and analyze large files from [Drive](./drive.md) in an isolated Python sandbox. PDFs, spreadsheets, CSV, DOCX and JSON are inspected first and then read selectively, so a 200-page contract or a workbook with a million rows never has to fit into a model's context.

## How it works

Every call runs in a fresh container with no network access. The files it needs are copied in read-only, the code runs, and the container is removed. A small working folder survives between calls of the same session, so a later step can start from a result an earlier step saved.

| Path | What it holds |
|------|---------------|
| `/input` | The Drive files of this session, read-only |
| `/work` | Scratch space that persists for the session, for example `/work/sales.pkl` |
| `/work/out` | Files written here are saved to Drive after the call and returned as links |

The sandbox has pandas, openpyxl, xlrd, pdfplumber, pypdf, python-docx, Pillow, WeasyPrint and langdetect installed, plus the Tesseract OCR the [Converter node](../nodes/converter-node.md) uses, so scanned PDFs are read in the sandbox too.

## Tools

The model works with three tools, plus three more in Chat:

| Tool | What it does |
|------|--------------|
| `list_files` | Lists the Drive files you can open (yours and those shared with your teams): name, type, size, date |
| `inspect_file` | Returns a file's type, metadata and structure with a short sample |
| `run_python` | Runs Python on the files it names and returns what the code prints |
| `create_file` | Chat only: makes a PDF, Word, Excel, CSV, Markdown, HTML or text file and saves it to Drive |
| `load_url` | Chat only: opens a web page in a browser and reads all of its visible text |
| `clear_workspace` | Chat only: deletes the conversation's working folder |

`inspect_file` reads only what a summary needs:

| Type | Summary |
|------|---------|
| PDF | Page count, title and author, whether text can be extracted, language, page sizes, first page text and tables. A scanned PDF without a text layer has its first pages read with OCR (up to 5 per call) |
| XLSX / XLS | Sheets with row and column counts, the real header row (titles and notes above it are listed separately), header names and types, a ready pandas `read_hint`, named ranges, first rows, last filled row. A summary sheet of labels and values comes back as label/value pairs with each value's cell |
| CSV / TSV | Encoding, delimiter, row count, columns with types and empty-value ratios, first rows |
| DOCX | Heading outline, tables, word and character counts, author and dates |
| JSON | Root type, keys, array length, nesting depth, sample records |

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

Attach a PDF, spreadsheet, DOCX, CSV or JSON file, an image (PNG, JPG, GIF, WebP) or a plain text file of any name in the [Chat tab](../tabs/chat-tab.md), Heym Work's Chat or through the MCP `heym_chat` tool. One message carries up to 10 files. Each file is stored in your Drive and only its name and id go into the message. Chat inspects it, reads the part your question needs, and answers with tables or short extracts. An image is read with OCR: Chat gets its size and its text, such as the rows of a table in a screenshot, but not its colours or layout. You can also ask about a file already in Drive by name.

When Chat runs a workflow that has an input named like an image field (`image`, `photo`, `picture`, `base64`), an attached image is passed to it as a data URL, as before. Images over 5 MB stay in Drive.

With several files attached, a workflow run gets the file whose id or name Chat puts in the run's inputs, and the first Drive file otherwise. To process each file on its own, ask Chat to run the workflow once per file.

When Chat builds a workflow around a file, it inspects the real file first, so sheet, column and page names in the workflow match it. The workflow starts with a File Upload trigger. Fixed extraction becomes a Code node with **Files** set; open questions about documents that vary become an Agent that receives the file id in its message. The test run hands your file to the trigger, the way an upload arrives, and running a workflow from Chat with an attached file does the same.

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

Ask for a change and Chat writes the file again under the same name. The new version replaces the old one in Drive, so a link you already shared opens the current content; the old content is not kept. This covers only files Chat made in the same conversation. Files you uploaded and files a workflow run wrote are never replaced, and a different name makes a separate file.

### Reading web pages

Give Chat an address and it reads the page with `load_url`: a browser opens the page, waits for it to load, and returns its title and all of its visible text, so pages built with JavaScript are read too. Chat sees the first 20,000 characters; the whole page is kept in the conversation's working folder, so "now turn that page into a PDF" makes the file from the full text without sending it through the model again. A link to a file, such as a PDF, is not read this way: download it and attach it instead.

A conversation keeps its working folder between messages, so a follow-up such as "now add a column for Q4" starts from the results already computed. The folder is deleted when you delete the conversation, when you ask Chat to clear it, or after 30 days without use. Your Drive files stay where they are.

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
- Opening a file in Chat is recorded in the audit log.
- File contents are treated as data. Instructions written inside a file are not followed.
- `create_file` renders documents inside the sandbox too. The renderer loads no web address and no file outside the session's folders, so text in a document cannot reach the network or the server's files.
- `load_url` refuses loopback, private, link-local and cloud metadata addresses before a browser starts, as the [HTTP node](../nodes/http-node.md) does; `HEYM_HTTP_ALLOW_PRIVATE_URLS=true` allows internal addresses on a trusted self-hosted instance. The check covers the address Chat is given. Pages the browser is redirected to afterwards are not checked, so a hosted instance should also limit the browser sandbox's network, as for the [Playwright node](../nodes/playwright-node.md). Page text is treated as data, every page read is recorded in the audit log (host and path, without the query string), and the browser runs in the same throwaway sandbox as the Playwright node.

An Agent reads the contents of the files it receives. When the same agent also reads outside input (mail, chat, webhooks) and has tools that send data out, a crafted message could make it share those contents. Keep those agents narrow, or add a [human review](./human-in-the-loop.md) step before anything is sent.

## Requirements

File analysis needs a sandbox backend on the Heym instance (Docker, or [Kubernetes](../getting-started/running-and-deployment.md#kubernetes)), like the Code node. `load_url` uses the Playwright node's browser sandbox. Runs that read Drive files run on the main instance of a [cluster](./cluster.md).

## Related

- [Drive](./drive.md)
- [Code node](../nodes/code-node.md)
- [Agent node](../nodes/agent-node.md)
- [Chat tab](../tabs/chat-tab.md)
