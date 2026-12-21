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
    headline: "Partial workflow edits and AI Fix, Prompt Suite imports, knowledge bases in clarification cards, regenerated replies, suggested prompts, and files and web pages in Chat",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Fix a failed run with one click, change parts of a large workflow without rewriting it, import past runs into Prompt Suites, choose or create a vector store while planning a RAG request, regenerate a reply, take the suggested next message, and have Chat make files and read web pages.",
      sectionOrder: ["assistant-changes", "prompt-history", "clarify-knowledge-bases", "chat-regenerate-next-prompt", "chat-files-and-pages"],
    },
    sections: [{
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
      id: "clarify-knowledge-bases",
      title: "Choose a knowledge base",
      blocks: [{
        type: "prose",
        markdown: "Heym Chat, AI Builder and Heym Work Chat offer accessible knowledge bases when a RAG request needs a source. **Create Vector Store** opens the same form as the Vector Stores or Knowledge page. Saving selects the new store in the clarification card so you can submit your answers and continue. AI Assistant replies also use tighter spacing between paragraphs and list items.",
      }],
      tour: {
        description: "Choose an existing knowledge base or create one from the clarification card.",
        useCases: ["Point a RAG workflow at the company handbook", "Choose a shared store for a policy question", "Create a vector store while planning a new workflow"],
        tourVisual: "clarify-knowledge-bases",
        docTarget: { categoryId: "tabs", slug: "vectorstores-tab", title: "Vector Stores" },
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
