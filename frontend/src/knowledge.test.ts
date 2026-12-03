import { describe, expect, it } from "vitest";
import { glossary, tools } from "./knowledge-data";
import { sourceModules } from "./Knowledge";
import { operationsFrom } from "./ApiExplorer";

describe("knowledge content", () => {
  it("has a substantive glossary and tools list", () => {
    expect(glossary.length).toBeGreaterThanOrEqual(12);
    expect(tools.length).toBeGreaterThanOrEqual(6);
    for (const [term, definition] of glossary) expect(definition.length, term).toBeGreaterThan(30);
  });

  it("lists only module names that the backend allowlist can serve", () => {
    for (const name of sourceModules) expect(name).toMatch(/^[a-z_]+$/);
    expect(sourceModules).not.toContain("config");
    expect(sourceModules).not.toContain("auth");
  });
});

describe("API explorer", () => {
  it("flattens paths and methods from an OpenAPI document", () => {
    const rows = operationsFrom({
      paths: {
        "/api/v1/tasks": { post: { summary: "Submit", tags: ["Tasks"] }, get: { summary: "List", tags: ["Tasks"] } },
      },
    });
    expect(rows).toEqual([
      { method: "POST", path: "/api/v1/tasks", summary: "Submit", tag: "Tasks" },
      { method: "GET", path: "/api/v1/tasks", summary: "List", tag: "Tasks" },
    ]);
  });
});
