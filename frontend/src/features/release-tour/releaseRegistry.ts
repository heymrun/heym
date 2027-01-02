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
    releaseId: "2026.44",
    publishedAt: new Date("2027-01-02T12:00:00Z"),
    headline: "One-time jobs in Chat, and websites with tools of their own",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Let Chat send an email or a Slack message for you without a workflow that stays behind, and find things on a website faster.",
      sectionOrder: ["chat-one-time-jobs", "chat-site-tools"],
    },
    sections: [{
      id: "chat-one-time-jobs",
      title: "Let Chat do something once",
      blocks: [{
        type: "prose",
        markdown: "Some jobs need no workflow: send this to Slack, email the report, add this row. Chat now asks whether to do it **once in a temporary workflow**, and which account to use. It runs the job, fixes it when a step fails, and never repeats a step that already worked. Afterwards the temporary workflow is deleted, and Chat asks whether a credential, table, variable or file you added only for this should go too. When Chat made a PDF or a report, it offers once to send it. Each one-time run stays in the run history.",
      }],
      tour: {
        description: "Ask Chat to send or save something once. It asks first, runs it one time and tidies up.",
        useCases: ["Email a report Chat just made", "Post one message to a Slack channel", "Add a single row to a spreadsheet"],
        tourVisual: "chat-one-time-jobs",
        docTarget: { categoryId: "tabs", slug: "chat-tab", title: "Chat Tab" },
      },
    }, {
      id: "chat-site-tools",
      title: "Chat uses the tools of a website",
      blocks: [{
        type: "prose",
        markdown: "Some websites, [heym.run](https://heym.run) among them, offer tools for AI agents through the WebMCP standard: a search, a summary, or a way to open the right page. When Chat works on such a website, its browser sees these tools and decides at each step whether one of them is quicker than clicking through the page. On every other website it can now search the whole text of a long page and go straight to the right place. A tool that only reads runs at once. One that would change something, such as making a booking, waits for you: you see its name and what it gets, and approve it, ask for a change, or decline.",
      }],
      tour: {
        description: "On websites that offer tools for AI agents, Chat finds things without clicking through every page.",
        useCases: ["Ask heym.run what Heym is and open its docs", "Find the opening hours on a long page", "Approve a booking before a website's tool makes it"],
        tourVisual: "chat-site-tools",
        docTarget: { categoryId: "reference", slug: "file-analysis", section: "using-a-website", title: "Using a website" },
      },
    }],
  },
  {
    releaseId: "2026.43",
    publishedAt: new Date("2026-12-26T12:00:00Z"),
    headline: "Gemini in your own Google Cloud project",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Run Gemini in your own Google Cloud project, in the location you choose.",
      sectionOrder: ["google-agent-platform"],
    },
    sections: [{
      id: "google-agent-platform",
      title: "Run Gemini in your Google Cloud project",
      blocks: [{
        type: "prose",
        markdown: "A **Google** credential can now call Gemini on Google Cloud's **Agent Platform (Vertex AI)**. Choose the endpoint in the credential, enter your project ID and a location, and Google bills that project. Keep requests in the European Union or the United States, or use the global endpoint for Gemini Helium. Chat, LLM and Agent nodes, guardrails, memory, Evals and Model Router all use it, and in the LLM and Agent nodes you set the reasoning effort next to the temperature. Credentials for Google AI Studio work as before.",
      }],
      tour: {
        description: "Add your project ID to a Google credential, and Gemini runs and is billed in your Google Cloud project.",
        useCases: ["Bill Gemini to your company's Google Cloud project", "Keep model requests in the European Union", "Use Gemini Helium in Chat and in your agents"],
        tourVisual: "google-agent-platform",
        docTarget: { categoryId: "reference", slug: "credentials", title: "Credentials" },
      },
    }],
  },
  {
    releaseId: "2026.42",
    publishedAt: new Date("2026-12-07T12:00:00Z"),
    headline: "Approval steps with change requests, and files in the AI Assistant",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Ask a person before a workflow goes on, and give the AI Assistant a file and have it build for what is in it.",
      sectionOrder: ["approval-step", "assistant-files"],
    },
    sections: [{
      id: "approval-step",
      title: "Ask a person before a workflow goes on",
      blocks: [{
        type: "prose",
        markdown: "The new **Approval** node asks and waits: approve a text, pick an answer, or fill in a form. A yes goes on, and a no stops what waits behind it. **Request changes** sends the text back with a note, the AI step writes it again, and Heym asks once more. Name who decides, let Heym ask in Slack too, and set when it reminds and when the run ends. The first answer counts and closes the question everywhere. Agents with human review take change requests and named people as well, the review page and HITL widgets show answers and form fields, and the run history keeps every round.",
      }],
      tour: {
        description: "Let a person approve, choose or fill in what is missing, in Heym or in Slack, before the next step runs.",
        useCases: ["Approve a reply before it goes to a customer", "Let the team pick a supplier in Slack or in Heym", "Ask for a missing order number and go on"],
        tourVisual: "approval-step",
        docTarget: { categoryId: "nodes", slug: "approval-node", title: "Approval" },
      },
    }, {
      id: "assistant-files",
      title: "Give the AI Assistant a file",
      blocks: [{
        type: "prose",
        markdown: "The AI Assistant on the canvas now takes files: click the paperclip, drop them anywhere on the panel, or paste a screenshot. It opens PDF, Excel, CSV, Word and image files in the sandbox Chat uses, reads scans and photos with OCR, and builds for what is really in them, such as the columns of your table or the fields of your invoice. Every look into a file shows as a step above the reply. It works in Agent, Ask and YOLO mode, the files stay with the conversation until you press **Clear**, and the assistant only reads them.",
      }],
      tour: {
        description: "Drop a file on the assistant and it builds the workflow for what is in it.",
        useCases: ["Build a workflow from a sample invoice", "Map the columns of a spreadsheet to a data table", "Ask what an error screenshot says"],
        tourVisual: "assistant-files",
        docTarget: { categoryId: "reference", slug: "ai-assistant", title: "AI Assistant" },
      },
    }],
  },
];
