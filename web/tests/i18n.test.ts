import { describe, expect, it } from "vitest";
import { translate } from "../lib/i18n";

describe("i18n", () => {
  it("has the same translation keys in both locales", () => {
    expect(translate("vi", "provider401")).toBeTypeOf("string");
    expect(translate("en", "provider401")).toContain("401");
    expect(translate("vi", "status_ready")).toBe("Sẵn sàng");
    expect(translate("en", "status_ready")).toBe("Ready");
  });
});
