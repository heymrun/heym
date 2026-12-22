import type { ReleaseEntry } from "@/features/release-tour/releaseTour.types";

/**
 * Source of truth for release notes and the tour that announces them.
 *
 * Adding a feature: append a section, list its id in `sectionOrder`, give it
 * `tour` metadata with a unique `tourVisual` key, and register a matching
 * visual component in `tourVisuals.ts`. Leave `tourEnabled` out: a release is
 * on by default, so the tour opens as soon as the work merges. Write
 * `tourEnabled: false` only to hold a release back on purpose.
 *
 * No revision to bump: the stored id is derived from the slide ids, so changing
 * `sectionOrder` re-marks the release unseen and the tour reopens on its own.
 *
 * The registry keeps only the five most recently published sections. When a sixth
 * arrives, drop the oldest one along with its visual component and its registration
 * in `tourVisuals.ts`, and trim any release entry left without sections.
 */
export const RELEASE_REGISTRY: ReleaseEntry[] = [
  {
    releaseId: "2026.42",
    publishedAt: new Date("2026-12-07T12:00:00Z"),
    headline: "A browser in Chat you can watch, partial workflow edits and AI Fix, Prompt Suite imports, regenerated replies, suggested prompts, and files and web pages in Chat",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Watch Chat work on a website, fix a failed run with one click, change parts of a large workflow without rewriting it, import past runs into Prompt Suites, regenerate a reply, take the suggested next message, and have Chat make files and read web pages.",
      sectionOrder: ["chat-browse-web", "assistant-changes", "prompt-history", "chat-regenerate-next-prompt", "chat-files-and-pages"],
    },
    sections: [{
      id: "chat-browse-web",
      title: "Watch Chat use a website",
      blocks: [{
        type: "prose",
        markdown: "Ask Chat to do something on a public website: open a page, scroll, search, filter, fill in a form, take a screenshot, or download an image or a file. While it works, the browser shows under the step with a pointer, so you see where it clicks, and one button shows it full screen. Screenshots and downloads are saved to Drive and appear in the reply, without a workflow. Before a form is sent, the browser pauses and shows you what it filled in: approve it, ask for a change, or decline. For a website where you have an account, set up a browser agent: Chat shows how to copy your session cookies, keeps them away from every AI model, and from then on `@name` works there signed in as you. It never types passwords or payment details.",
      }],
      tour: {
        description: "Give Chat a task on a public website and watch it work, with a pointer that shows every click.",
        useCases: ["Take a screenshot of a pricing page", "Fill in a contact form and check it before it is sent", "Work on a website signed in, with a browser agent"],
        tourVisual: "chat-browse-web",
        docTarget: { categoryId: "reference", slug: "file-analysis", title: "File Analysis" },
      },
    }, {
      id: "assistant-changes",
      title: "Fix and edit only what needs to change",
      blocks: [{
        type: "prose",
        markdown: "The AI Assistant, Chat and MCP `heym_chat` now edit an existing workflow in parts: they send only the fields, nodes and connections that change, often several at once, and leave everything else exactly as it was. A small change to a very large workflow takes seconds. In the execution log, a failed node has **AI Fix**, which opens the assistant in Agent mode with the error, and **Go to Node**, which centers and zooms the canvas on that node. The message boxes also grow further with a long or pasted text.",
      }],
      tour: {
        description: "Let the assistant fix a failed node, and change a large workflow without writing it again.",
        useCases: ["Fix a failed node from the execution log", "Change one rule in a very long prompt", "Find a failed node on a crowded canvas"],
        tourVisual: "assistant-changes",
        docTarget: { categoryId: "reference", slug: "ai-assistant", title: "AI Assistant" },
      },
    }, {
      id: "prompt-history",
      title: "Turn past runs into test cases",
      blocks: [{
        type: "prose",
        markdown: "In a Prompt Suite, choose **Import from History** to review recorded inputs and replies from an LLM or Agent node. Select examples and edit the expected answers before comparing models. To start a new suite, use the **+** button at the bottom right of Evals.",
      }],
      tour: {
        description: "Build a Prompt Suite from workflow examples you already have. The + button at the bottom right starts a new suite.",
        useCases: ["Save a tricky support question", "Check a prompt change against past replies", "Review cases that used tools"],
        tourVisual: "prompt-history",
        docTarget: { categoryId: "tabs", slug: "evals-tab", title: "Evals" },
      },
    }, {
      id: "chat-regenerate-next-prompt",
      title: "Regenerate replies, take the next prompt",
      blocks: [{
        type: "prose",
        markdown: "**Regenerate** under the latest reply in Chat writes a new answer to the same message and keeps the earlier one: the arrows next to it switch between versions, and your next message continues from the version shown. Actions a reply already took, such as running or saving a workflow or changing a board, never run again: a reply that acted asks first and lists them, and its new answer gets read-only tools. When a reply finishes, the message field suggests a likely next message in grey, in the language you write in, and a reply that finished in the background has one ready when you open the chat. **Tab** takes it so you can edit it, **Escape** dismisses it, and nothing is sent until you press Enter. Heym Work's Chat has both.",
      }],
      tour: {
        description: "Get a new answer without repeating what the old one did, and continue with a suggested next message.",
        useCases: ["Ask for a shorter or clearer answer to the same question", "Compare two answers and continue from the better one", "Follow up on a run report with one key press"],
        tourVisual: "chat-regenerate-next-prompt",
        docTarget: { categoryId: "tabs", slug: "chat-tab", title: "Chat" },
      },
    }, {
      id: "chat-files-and-pages",
      title: "Make files and read web pages in Chat",
      blocks: [{
        type: "prose",
        markdown: "Ask Chat for a file and it makes one: PDF, Word, Excel, CSV, Markdown, HTML or text, saved to Drive with a link. \"Turn these two photos into one PDF\" puts each photo on its own page, and a table becomes an Excel sheet with a bold header row. Give Chat a web address and it opens the page in a browser and reads all of its text, so you can summarize an article or turn it into a document without copying anything. Heym Work's Chat and MCP `heym_chat` have both.",
      }],
      tour: {
        description: "Get PDF, Word and Excel files from a chat message, and let Chat read the web pages you share.",
        useCases: ["Combine photos of receipts into one PDF", "Put a table from the conversation into Excel", "Turn a web article into a Word document"],
        tourVisual: "chat-files-and-pages",
        docTarget: { categoryId: "reference", slug: "file-analysis", title: "File Analysis" },
      },
    }],
  },
];
