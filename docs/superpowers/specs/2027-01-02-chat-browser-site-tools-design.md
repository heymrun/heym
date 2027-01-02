# Chat browser: the website's own tools (WebMCP) and `find`

Date: 2027-01-02
Status: approved

## Problem

`browse_web` often does not find what it was asked for in the first view of a page. The model gets
8,000 characters of text near the screen, 120 controls and 30 images, and then scrolls, reads the
page in parts of 15,000 characters or opens search pages. Two things shorten that:

1. Some websites offer tools to agents themselves (WebMCP). One call answers what would take a search
   page to read.
2. On every other website, a search through the whole page for the words that are wanted.

## Measured before the design

With the real driver (Chromium 145, proxy, reduced automation flags), on 2027-01-02:

| | By page | By the site's tool |
| --- | --- | --- |
| Allbirds, "wool runner" | 5.6 s, view of 29,990 characters | 0.2 s, 3,549 characters |
| Kylie Cosmetics, "matte lipstick" | 4.1 s, 20,795 characters | 0.3 s, 5,530 characters |

- Two Shopify stores register 12 tools each, Target one, heym.run three. Gymshark and Instacart have
  none. Etsy, Expedia, Redfin and Booking do not let the sandbox in, with or without this change.
- Every site above had registered its tools by the time `open` returned, so no extra wait is needed.
- All descriptions and schemas of one store are 15,000 characters. Names, short descriptions and a
  compact list of parameters are 2,700.
- Stores mark tools that only navigate as not read-only, and read over `POST` with GraphQL queries.

## Decisions

- **Heym brings the API itself.** A script in every page provides `window.toolManager` (the current
  spec), `document.modelContext` (what Chrome's trial has) and `navigator.modelContext` (its old
  name) as one object, and keeps what the page registers. Chromium's own support starts with 149,
  needs a flag and is changing its API; the sandbox has 145. Rejected: upgrading Playwright and
  using the experimental DevTools domain. With it, Target's tool was not visible at all.
- **The model in the browser decides**, per round. It sees the page and the site's tools together.
  The chat model cannot know before the page is open.
- **The chat model passes the wish on and learns what there was.** When the user asks for the
  website's tools, it says so in `task`. `website_tools` in the result has the titles the pages
  offered and the ones used. A first version told the chat model not to mention them in `task`: the
  browser then never heard that the user wanted them, and the chat could not say what the site has.
- **The existing approval decides what may be changed.** No new kind of permission.
- Only tools of the page itself count, not of frames in it, and only on secure pages, as in Chrome.
- Forms that are marked up as tools (`toolname`) are ordinary forms to the browser and stay that.

## Parts

| Part | Role |
| --- | --- |
| `chat_browser/site_tools.py` | In the sandbox: the scripts for the page, the cleaned list, a tool's answer, what a call would change |
| `chat_browser/page_find.py` | In the sandbox: the passages of a page that have the wanted words |
| `chat_browser/driver.py` | The actions `site_tool` and `find`, and holding back what would change something |
| `chat_browser/agent.py` | The list in the page view, the two tools for the model, steps, results |
| `ChatBrowserApproval.vue` | Asks about a tool in its own words instead of "presses the button" |

## The list

The page view gets a block `Tools of this website`, one line per tool:

    - search_catalog(catalog: {query: string, pagination?: {limit?: integer}}): Search the store ...

At most 30 tools, 160 characters of description, 400 of parameters. Names must be 1 to 128 letters,
digits, `_`, `-` or `.`. Tools for developers are left out. The model gets `site_tool` only
while the page has tools.

## A call

`site_tool(name, input)`:

1. The tool is looked up on the page as it is now. Missing required parameters are said without a
   call, with the tool's schema.
2. Values for passwords, codes and card details are refused, by parameter name and by card number.
3. What may run without a question:

   | The tool | What happens |
   | --- | --- |
   | says that it only reads, and is not named after an act or a change such as `update_` | Runs |
   | says that it is consequential, or is named after an act such as `delete_`, `book_`, `send_` | The user is asked first |
   | anything else, also one that says it reads but is named otherwise | Runs while requests that change something are held back. When one is, the user is asked |

   Held back is every request that is not `GET`, goes to the site or carries what was passed to the
   tool, and is neither a measurement nor a GraphQL query. A page with a WebSocket of its own is
   asked about first, because nothing can be held back there.

   Real shops send a lot by themselves: analytics on their own address, and requests of the next
   page as soon as it loads. The first version took them for the tool's and asked before a search.
   So the watch ends half a second after the tool has answered, which still catches what a tool
   sets off without waiting for it, or when the page the tool asked for is there. Values that the
   tool put into the address of the page, such as the words of a search, do not count in requests
   to other sites either: session recorders report every new address.
4. The question shows the tool's name and every value that was passed. Yes calls the same tool with
   the same values, once. Auto-approve, changes, decline, `send_form` for clients without the
   question and the audit work as for a form.
5. The answer goes to the model as page text, at most 10,000 characters. A tool that moved the page
   says so. After 20 seconds the model is told that the tool is still working.

A tool that says it reads while it changes something gains nothing: a page can send such a request
by itself at any time.

## `find`

`find(text)` searches all text of the page, on screen or not, without regard to case and accents. It
returns the places that have the phrase or most of its words, with the lines around them and the
addresses of links, at most 6,000 characters, and scrolls to the best one, so the next page view
lists the controls there. What a page loads only while scrolling is not covered, and the answer says so.

It counts as looking around: new words that were found are progress, the same words again are not.

## Security

- Names, descriptions and answers of tools are page text: inside the page block, never in the
  system prompt, and with a browser agent's address left out.
- Everything a tool causes leaves through the same proxy. Results pass the filter that removes
  session cookies and typed secrets.
- Nothing the user typed into Heym's form and nothing from the vault can be passed to a tool: the
  model does not have it.

## Tests

- Real Chromium against a local site: all three API names, unregistering, frames, reading, holding
  back, what a page sends by itself, approval, navigation, failing tools, secrets, `find` on long
  pages.
- Scripted loop: list, offering, results, steps, question, no endless repeats.
- Frontend: parsing and wording of the question; Playwright for the question on screen.
- By hand: heym.run and public stores through the real driver, with a scripted model.

## Not included

Signing up for Chrome's trial, tools of embedded frames, showing tools in the live view.
