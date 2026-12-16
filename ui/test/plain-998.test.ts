// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, Text the console shows).
// Issue 998: no escape a board wrote into a posting reaches the screen, and a requirement shows without its list's
// marker; any other backslash, and what is stored, stay as they are.

import { describe, expect, it } from "vitest";
import { ownHeight } from "../src/kit/ownScroll";
import { requirementText, unescaped } from "../src/kit/plain";

describe("text the console shows", () => {
  it("drops the backslash before a punctuation mark", () => {
    expect(unescaped("\\- Build agents for R\\&D at 50\\% of the time")).toBe("- Build agents for R&D at 50% of the time");
    expect(unescaped("\\---\n\\# Title \\_x\\_")).toBe("---\n# Title _x_");
    expect(unescaped(null)).toBeNull();
  });

  it("keeps a backslash before anything else", () => {
    expect(unescaped("C:\\Users\\robin and \\d+")).toBe("C:\\Users\\robin and \\d+");
  });

  it("a requirement loses its list marker, escaped or not, and its escapes", () => {
    expect(requirementText("\\- You understand why enterprise AI requires strict guardrails."))
      .toBe("You understand why enterprise AI requires strict guardrails.");
    expect(requirementText("- Python \\& Go")).toBe("Python & Go");
    expect(requirementText("• Kubernetes")).toBe("Kubernetes");
    expect(requirementText("-15% latency")).toBe("-15% latency");             // a minus with no space is the text's own
    expect(requirementText(null)).toBeNull();
  });
});

describe("a column that scrolls on its own", () => {
  it("is the window below its top, less the gap, and never under 160 px", () => {
    expect(ownHeight(900, 200)).toBe(684);
    expect(ownHeight(900, -40)).toBe(884);                                    // scrolled past: the whole window
    expect(ownHeight(300, 250)).toBe(160);
  });
});
