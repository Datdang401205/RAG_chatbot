import { describe, expect, it } from "vitest";
import { translate, translateAuthError } from "../lib/i18n";

describe("i18n", () => {
  it("has the same translation keys in both locales", () => {
    expect(translate("vi", "provider401")).toBeTypeOf("string");
    expect(translate("en", "provider401")).toContain("401");
    expect(translate("vi", "status_ready")).toBe("Sẵn sàng");
    expect(translate("en", "status_ready")).toBe("Ready");
    expect(translate("vi", "freeStartupNotice")).toBe("Máy chủ miễn phí có thể mất khoảng một phút để khởi động");
    expect(translate("en", "freeStartupNotice")).toBe("Free servers may take about a minute to start");
    expect(translate("vi", "freeUploadNotice")).toBe("Tài liệu bạn tải lên chỉ lưu tạm thời và sẽ mất khi máy chủ khởi động lại");
    expect(translate("en", "freeUploadNotice")).toBe("Uploaded documents are temporary and disappear when the server restarts");
    expect(translate("vi", "sample")).toBe("mẫu");
    expect(translate("en", "sample")).toBe("sample");
  });

  it("maps auth error codes in both locales and falls back for unknown codes", () => {
    const codes = [
      "invalid_email",
      "weak_password",
      "invalid_invite",
      "email_taken",
      "incorrect_credentials",
      "too_many_attempts",
    ] as const;

    for (const code of codes) {
      const viMessage = translateAuthError("vi", code);
      const enMessage = translateAuthError("en", code);
      expect(viMessage).toBeTypeOf("string");
      expect(enMessage).toBeTypeOf("string");
      expect(viMessage).not.toBe(translate("vi", "requestFailed"));
      expect(enMessage).not.toBe(translate("en", "requestFailed"));
      expect(viMessage).not.toBe(enMessage);
    }

    expect(translateAuthError("vi", "unknown_code")).toBe(translate("vi", "requestFailed"));
    expect(translateAuthError("en", "unknown_code")).toBe(translate("en", "requestFailed"));
  });
});
