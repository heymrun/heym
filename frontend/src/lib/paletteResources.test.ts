import { describe, expect, it } from "vitest";

import type { CredentialListItem } from "@/types/credential";
import type { DashboardSummary } from "@/types/dashboard";
import type { DataTableListItem } from "@/types/dataTable";

import {
  credentialResources,
  dashboardResources,
  dataTableResources,
  paletteResourceTarget,
  searchPaletteResources,
} from "@/lib/paletteResources";
import { parsePaletteQuery } from "@/lib/paletteSearch";

function table(id: string, name: string, extra: Partial<DataTableListItem> = {}): DataTableListItem {
  return {
    id,
    name,
    description: null,
    column_count: 1,
    row_count: 0,
    owner_id: "u-1",
    is_shared: false,
    shared_by: null,
    shared_by_team: null,
    permission: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...extra,
  };
}

function dashboard(id: string, name: string, sharedBy: string | null = null): DashboardSummary {
  return {
    id,
    name,
    permission: sharedBy ? "read" : "owner",
    owner_name: null,
    shared_by: sharedBy,
    record_format: "id",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function credential(
  id: string,
  name: string,
  extra: Partial<CredentialListItem> = {},
): CredentialListItem {
  return {
    id,
    name,
    type: "openai",
    masked_value: "sk-...abcd",
    header_key: null,
    created_at: "2026-01-01T00:00:00Z",
    ...extra,
  };
}

const TABLES = dataTableResources([
  table("t-1", "Orders", { description: "Input of the converter" }),
  table("t-2", "Converter"),
  table("t-3", "Customers"),
]);

function names(query: string, resources = TABLES, kind = resources[0]!.kind): string[] {
  return searchPaletteResources(resources, kind, parsePaletteQuery(query).terms).map(
    (item) => item.name,
  );
}

describe("searchPaletteResources", () => {
  it("finds a data table by name, then by description", () => {
    expect(names("converter")).toEqual(["Converter", "Orders"]);
  });

  it("lists everything without a query", () => {
    expect(names("")).toEqual(["Orders", "Converter", "Customers"]);
  });

  it("reads a word for the kind as a hint, not as part of the name", () => {
    expect(names("customers table")).toEqual(["Customers"]);
    expect(names("data table customers")).toEqual(["Customers"]);
    expect(names("tables")).toHaveLength(3);
    expect(names("customers dashboard")).toEqual([]);
  });

  it("puts a name with the kind word in it first", () => {
    const dashboards = dashboardResources([
      dashboard("d-1", "Sales"),
      dashboard("d-2", "Sales dashboard"),
      dashboard("d-3", "Support"),
    ]);
    expect(names("sales dashboard", dashboards)).toEqual(["Sales dashboard", "Sales"]);
  });

  it("finds credentials by type and never by their masked value", () => {
    const credentials = credentialResources([
      credential("c-1", "Support key"),
      credential("c-2", "Repo", { type: "github" }),
    ]);
    expect(names("openai", credentials)).toEqual(["Support key"]);
    expect(names("abcd", credentials)).toEqual([]);
    expect(JSON.stringify(credentials)).not.toContain("sk-");
  });
});

describe("the line under the name", () => {
  it("says who shared the item", () => {
    expect(dashboardResources([dashboard("d-1", "Sales", "owner@example.com")])[0]!.detail).toBe(
      "Dashboard · Shared by owner@example.com",
    );
    expect(TABLES.map((item) => item.detail)).toEqual([
      "Input of the converter",
      "Data table",
      "Data table",
    ]);
  });
});

describe("paletteResourceTarget", () => {
  it("names the item itself, not only its tab", () => {
    expect(paletteResourceTarget({ kind: "data-table", id: "t-1" })).toEqual({
      path: "/",
      query: { tab: "datatable/t-1" },
    });
    expect(paletteResourceTarget({ kind: "dashboard", id: "d-1" })).toEqual({
      path: "/",
      query: { tab: "dashboard", dashboard: "d-1" },
    });
    expect(paletteResourceTarget({ kind: "credential", id: "c-1" })).toEqual({
      path: "/",
      query: { tab: "credentials", credential: "c-1" },
    });
  });
});
