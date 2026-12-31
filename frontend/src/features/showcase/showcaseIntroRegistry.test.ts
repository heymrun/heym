import { existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { ShowcaseContext } from "@/features/showcase/showcase.types";
import {
  getShowcaseIntroPreview,
  SHOWCASE_INTRO_PREVIEW_BY_CONTEXT,
} from "@/features/showcase/showcaseIntroRegistry";

const PUBLIC = fileURLToPath(new URL("../../../public", import.meta.url));

describe("pictures of the screens", () => {
  it("has a light and a dark picture for every screen", () => {
    const contexts = Object.keys(SHOWCASE_INTRO_PREVIEW_BY_CONTEXT) as ShowcaseContext[];
    const missing = contexts
      .flatMap((context) => [false, true].map((isDark) => getShowcaseIntroPreview(context, isDark)))
      .filter((path) => !existsSync(`${PUBLIC}${path}`));
    expect(missing).toEqual([]);
  });
});

describe("public folder", () => {
  it("contains no recordings: screens are shown as pictures made from invented data", () => {
    const names = readdirSync(PUBLIC, { recursive: true, encoding: "utf8" });
    expect(names.filter((name) => /\.(webm|mp4)$/i.test(name))).toEqual([]);
  });
});
