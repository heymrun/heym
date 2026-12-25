/**
 * The user's data tables, dashboards and credentials in the Ctrl+K palette: what each row
 * shows, which words find it, and the page that opens it.
 */
import type { LocationQueryRaw } from "vue-router";

import type { CredentialListItem } from "@/types/credential";
import type { DashboardSummary } from "@/types/dashboard";
import type { DataTableListItem } from "@/types/dataTable";

import { rankByPaletteScore } from "@/lib/paletteSearch";
import { CREDENTIAL_TYPE_LABELS } from "@/types/credential";

export type PaletteResourceKind = "data-table" | "dashboard" | "credential";

export interface PaletteResource {
  kind: PaletteResourceKind;
  id: string;
  name: string;
  /** The line under the name. */
  detail: string;
  /** Searched after the name, at half weight. */
  keywords: string[];
}

export interface PaletteResourceTarget {
  path: string;
  query: LocationQueryRaw;
}

const KIND_WORDS: Record<PaletteResourceKind, string[]> = {
  "data-table": ["table", "tables", "datatable", "datatables"],
  dashboard: ["dashboard", "dashboards"],
  credential: ["credential", "credentials"],
};

function withSharer(text: string, sharedBy: string | null | undefined): string {
  return sharedBy ? `${text} · Shared by ${sharedBy}` : text;
}

export function dataTableResources(tables: DataTableListItem[]): PaletteResource[] {
  return tables.map((table) => ({
    kind: "data-table",
    id: table.id,
    name: table.name,
    detail: withSharer(table.description?.trim() || "Data table", table.shared_by),
    keywords: table.description ? [table.description] : [],
  }));
}

export function dashboardResources(dashboards: DashboardSummary[]): PaletteResource[] {
  return dashboards.map((dashboard) => ({
    kind: "dashboard",
    id: dashboard.id,
    name: dashboard.name,
    detail: withSharer("Dashboard", dashboard.shared_by),
    keywords: [],
  }));
}

export function credentialResources(credentials: CredentialListItem[]): PaletteResource[] {
  return credentials.map((credential) => {
    const typeLabel = CREDENTIAL_TYPE_LABELS[credential.type] ?? credential.type;
    return {
      kind: "credential",
      id: credential.id,
      name: credential.name,
      detail: withSharer(typeLabel, credential.shared_by),
      keywords: [typeLabel],
    };
  });
}

/** The query without the words that only name the kind: "converter table" looks for "converter". */
function termsWithoutKind(kind: PaletteResourceKind, terms: string[]): string[] {
  const words = KIND_WORDS[kind];
  return terms.filter((term, index) => {
    const isDataOfDataTable =
      kind === "data-table" && term === "data" && words.includes(terms[index + 1] ?? "");
    return !words.includes(term) && !isDataOfDataTable;
  });
}

/**
 * Matches for a query, best first. A word naming the kind never hides anything: "sales
 * dashboard" finds "Sales dashboard" first and then "Sales", and "credentials" lists them all.
 */
export function searchPaletteResources(
  resources: PaletteResource[],
  kind: PaletteResourceKind,
  terms: string[],
): PaletteResource[] {
  const fields = (item: PaletteResource): { label: string; others: string[] } => ({
    label: item.name,
    others: item.keywords,
  });
  const byEveryWord = rankByPaletteScore(resources, terms, fields);
  const found = new Set(byEveryWord.map((item) => item.id));
  const byName = rankByPaletteScore(resources, termsWithoutKind(kind, terms), fields);
  return [...byEveryWord, ...byName.filter((item) => !found.has(item.id))];
}

/** The page that opens the item itself, not only the tab that lists it. */
export function paletteResourceTarget(
  resource: Pick<PaletteResource, "kind" | "id">,
): PaletteResourceTarget {
  switch (resource.kind) {
    case "data-table":
      return { path: "/", query: { tab: `datatable/${resource.id}` } };
    case "dashboard":
      return { path: "/", query: { tab: "dashboard", dashboard: resource.id } };
    case "credential":
      return { path: "/", query: { tab: "credentials", credential: resource.id } };
  }
}
