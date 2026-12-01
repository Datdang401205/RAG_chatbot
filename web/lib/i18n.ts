import { useEffect, useState } from "react";

export type Locale = "vi" | "en";

const LOCALE_KEY = "rag_locale";

const vi = {
  appName: "RAG Chatbot",
  tagline: "Trả lời từ tài liệu của bạn",
  chat: "Trò chuyện",
  documents: "Tài liệu",
  signOut: "Đăng xuất",
  language: "Ngôn ngữ",
  theme: "Chủ đề",
  ready: "Sẵn sàng",
  thinking: "Đang suy nghĩ",
  aboutAnswer: "Chi tiết câu trả lời",
  firstToken: "Token đầu",
  totalTime: "Tổng thời gian",
  waking: "Đang đánh thức máy chủ…",
  warming: "Đang chuẩn bị mô hình…",
  freeStartupNotice: "Máy chủ miễn phí có thể mất khoảng một phút để khởi động",
  error: "Lỗi",
  loginTitle: "Đăng nhập",
  registerTitle: "Tạo tài khoản",
  email: "Email",
  emailPlaceholder: "ban@example.com",
  password: "Mật khẩu",
  confirmPassword: "Xác nhận mật khẩu",
  inviteCode: "Mã mời",
  showPassword: "Hiện mật khẩu",
  hidePassword: "Ẩn mật khẩu",
  signIn: "Đăng nhập",
  signingIn: "Đang đăng nhập",
  register: "Tạo tài khoản",
  registering: "Đang tạo tài khoản",
  noAccount: "Chưa có tài khoản?",
  haveAccount: "Đã có tài khoản?",
  signedInAs: "Tài khoản",
  passwordTooShort: "Mật khẩu phải có ít nhất 8 ký tự.",
  passwordTooLong: "Mật khẩu không được vượt quá 128 ký tự.",
  passwordMismatch: "Mật khẩu xác nhận không khớp.",
  invalidPassword: "Mật khẩu không đúng.",
  error_invalid_email: "Địa chỉ email không hợp lệ.",
  error_weak_password: "Mật khẩu phải có từ 8 đến 128 ký tự.",
  error_invalid_invite: "Mã mời không hợp lệ.",
  error_email_taken: "Email này đã được đăng ký.",
  error_incorrect_credentials: "Email hoặc mật khẩu không đúng.",
  error_too_many_attempts: "Quá nhiều lần thử. Vui lòng chờ một phút rồi thử lại.",
  question: "Câu hỏi",
  questionPlaceholder: "Đặt câu hỏi về tài liệu đã tải lên...",
  send: "Gửi",
  stop: "Dừng",
  sources: "Nguồn trích dẫn",
  noSources: "Chưa có trích dẫn.",
  page: "trang",
  score: "độ khớp",
  contexts: "Số ngữ cảnh",
  askAgain: "Gợi ý",
  late: "Bạn đã gửi quá nhanh. Vui lòng chờ một chút rồi thử lại.",
  quota: "Bạn đã hết lượt hôm nay. Vui lòng quay lại ngày mai.",
  provider401: "Mô hình trả lỗi xác thực (401). Vui lòng báo quản trị viên.",
  provider404: "Mô hình hoặc tài nguyên không tồn tại (404). Vui lòng báo quản trị viên.",
  provider429: "Mô hình đang quá tải (429). Vui lòng thử lại sau.",
  streamFailed: "Không thể kết nối tới luồng trả lời.",
  requestFailed: "Yêu cầu không thành công. Vui lòng thử lại.",
  unsupportedFile: "Tệp có định dạng không được hỗ trợ.",
  uploadTitle: "Quản lý tài liệu",
  upload: "Tải lên",
  uploading: "Đang tải lên",
  retry: "Thử lại",
  delete: "Xóa",
  confirmDelete: "Xóa tài liệu này?",
  confirmDeleteBody: "Tài liệu và các đoạn đã nhúng sẽ bị xóa vĩnh viễn. Không thể hoàn tác.",
  status: "Trạng thái",
  file: "Tệp",
  sample: "mẫu",
  actions: "Thao tác",
  pages: "Số trang",
  chunks: "Đoạn",
  stats: "Thống kê",
  noDocuments: "Chưa có tài liệu. Tải lên PDF, Word, PowerPoint, Excel, Markdown hoặc văn bản để bắt đầu.",
  loadingDocuments: "Đang tải tài liệu…",
  uploadFormats: "PDF, Word, PowerPoint, Excel, HTML, CSV, JSON, XML, Markdown hoặc văn bản · giới hạn dung lượng do máy chủ quy định.",
  documentsReady: "Tài liệu sẵn sàng",
  callsToday: "Lượt hôm nay",
  status_uploaded: "Đã tải",
  status_parsing: "Đang phân tích",
  status_embedding: "Đang nhúng",
  status_generating: "Đang trả lời",
  status_ready: "Sẵn sàng",
  status_failed: "Thất bại",
  status_deleted: "Đã xóa",
  close: "Đóng",
  markdown: "Markdown",
  markdownRendered: "Hiển thị",
  markdownRaw: "Mã nguồn",
  downloadMd: "Tải .md",
  reparseWith: "Phân tích lại bằng…",
  reparseMarkitdown: "MarkItDown (cục bộ, miễn phí)",
  reparseLlamaparse: "LlamaParse (trực tuyến)",
  confirmReparse: "Xác nhận phân tích lại",
  confirmReparseBody:
    "Tài liệu sẽ được chuyển đổi lại và toàn bộ vector cũ sẽ bị thay thế.",
  confirmReparseLlama:
    "LlamaParse dùng hạn mức trực tuyến và có thể tiêu thụ tín dụng đám mây của bạn.",
  cancel: "Hủy",
  confirm: "Xác nhận",
  parserUsed: "Bộ chuyển đổi",
  parserMarkitdown: "MarkItDown",
  parserLlamaparse: "LlamaParse",
  parserLocal: "Cục bộ",
  fallbackNote: "Lý do chuyển sang MarkItDown",
  markdownTruncated: "Nội dung đã bị cắt bớt (200 kB).",
  markdownMissing: "Chưa có Markdown cho tài liệu này.",
  markdownLoadFailed: "Không tải được Markdown.",
  reparseQueued: "Đã xếp hàng phân tích lại.",
  uploadOfflineHint: "Tệp Word/PowerPoint/Excel được chuyển đổi cục bộ, miễn phí.",
  dataProcessingNotice:
    "Tài liệu và câu hỏi được xử lý bởi dịch vụ AI bên thứ ba (Cohere; LlamaParse cho một số tệp PDF). Không tải lên thông tin nhạy cảm.",
  freeUploadNotice:
    "Tài liệu bạn tải lên chỉ lưu tạm thời và sẽ mất khi máy chủ khởi động lại",
} as const;

const en: Record<keyof typeof vi, string> = {
  appName: "RAG Chatbot",
  tagline: "Answers from your documents",
  chat: "Chat",
  documents: "Documents",
  signOut: "Sign out",
  language: "Language",
  theme: "Theme",
  ready: "Ready",
  thinking: "Thinking",
  aboutAnswer: "About this answer",
  firstToken: "First token",
  totalTime: "Total time",
  waking: "Waking the server…",
  warming: "Preparing the model…",
  freeStartupNotice: "Free servers may take about a minute to start",
  error: "Error",
  loginTitle: "Sign in",
  registerTitle: "Create account",
  email: "Email",
  emailPlaceholder: "you@example.com",
  password: "Password",
  confirmPassword: "Confirm password",
  inviteCode: "Invite code",
  showPassword: "Show password",
  hidePassword: "Hide password",
  signIn: "Sign in",
  signingIn: "Signing in",
  register: "Create account",
  registering: "Creating account",
  noAccount: "Don't have an account?",
  haveAccount: "Already have an account?",
  signedInAs: "Account",
  passwordTooShort: "Password must be at least 8 characters.",
  passwordTooLong: "Password must be at most 128 characters.",
  passwordMismatch: "Passwords do not match.",
  invalidPassword: "Incorrect password.",
  error_invalid_email: "Please enter a valid email address.",
  error_weak_password: "Password must be between 8 and 128 characters.",
  error_invalid_invite: "Invalid invite code.",
  error_email_taken: "An account with this email already exists.",
  error_incorrect_credentials: "Incorrect email or password.",
  error_too_many_attempts: "Too many attempts. Please wait a minute and try again.",
  question: "Question",
  questionPlaceholder: "Ask a question about the uploaded documents...",
  send: "Send",
  stop: "Stop",
  sources: "Citations",
  noSources: "No citations yet.",
  page: "page",
  score: "score",
  contexts: "Contexts",
  askAgain: "Suggestions",
  late: "You are sending too quickly. Please wait and try again.",
  quota: "You have reached today's limit. Please return tomorrow.",
  provider401: "The model returned an authentication error (401). Contact an administrator.",
  provider404: "The model or resource was not found (404). Contact an administrator.",
  provider429: "The model is overloaded (429). Please try again later.",
  streamFailed: "Could not connect to the answer stream.",
  requestFailed: "The request failed. Please try again.",
  unsupportedFile: "A file has an unsupported format.",
  uploadTitle: "Document management",
  upload: "Upload",
  uploading: "Uploading",
  retry: "Retry",
  delete: "Delete",
  confirmDelete: "Delete this document?",
  confirmDeleteBody: "The document and its embedded chunks will be removed permanently. This cannot be undone.",
  status: "Status",
  file: "File",
  sample: "sample",
  actions: "Actions",
  pages: "Pages",
  chunks: "Chunks",
  stats: "Stats",
  noDocuments: "No documents yet. Upload a PDF, Word, PowerPoint, Excel, Markdown or text file to begin.",
  loadingDocuments: "Loading documents…",
  uploadFormats: "PDF, Word, PowerPoint, Excel, HTML, CSV, JSON, XML, Markdown or text · size limit is set by the server.",
  documentsReady: "Ready documents",
  callsToday: "Calls today",
  status_uploaded: "Uploaded",
  status_parsing: "Parsing",
  status_embedding: "Embedding",
  status_generating: "Generating",
  status_ready: "Ready",
  status_failed: "Failed",
  status_deleted: "Deleted",
  close: "Close",
  markdown: "Markdown",
  markdownRendered: "Rendered",
  markdownRaw: "Raw",
  downloadMd: "Download .md",
  reparseWith: "Re-parse with…",
  reparseMarkitdown: "MarkItDown (local, free)",
  reparseLlamaparse: "LlamaParse (online)",
  confirmReparse: "Confirm re-parse",
  confirmReparseBody:
    "The document will be converted again and all of its vectors replaced.",
  confirmReparseLlama:
    "LlamaParse uses online quota and may consume your cloud credits.",
  cancel: "Cancel",
  confirm: "Confirm",
  parserUsed: "Parser",
  parserMarkitdown: "MarkItDown",
  parserLlamaparse: "LlamaParse",
  parserLocal: "Local",
  fallbackNote: "Reason for MarkItDown fallback",
  markdownTruncated: "Content truncated (200 kB).",
  markdownMissing: "No Markdown is available for this document yet.",
  markdownLoadFailed: "Could not load Markdown.",
  reparseQueued: "Re-parse queued.",
  uploadOfflineHint: "Word/PowerPoint/Excel files are converted locally, for free.",
  dataProcessingNotice:
    "Documents and questions are processed by third-party AI services (Cohere; LlamaParse for some PDFs). Do not upload sensitive information.",
  freeUploadNotice:
    "Uploaded documents are temporary and disappear when the server restarts",
};

export type TranslationKey = keyof typeof vi;

export function getLocale(): Locale {
  if (typeof window === "undefined") return "vi";
  let stored: string | null = null;
  try {
    stored = localStorage.getItem(LOCALE_KEY);
  } catch {
    stored = null;
  }
  if (stored === "vi" || stored === "en") return stored;
  return navigator.language.toLowerCase().startsWith("en") ? "en" : "vi";
}

export function setLocale(locale: Locale): void {
  try {
    localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    document.documentElement.lang = locale;
  }
  document.documentElement.lang = locale;
  window.dispatchEvent(new Event("locale:change"));
}

const authErrorKeys: Record<string, TranslationKey> = {
  invalid_email: "error_invalid_email",
  weak_password: "error_weak_password",
  invalid_invite: "error_invalid_invite",
  email_taken: "error_email_taken",
  incorrect_credentials: "error_incorrect_credentials",
  too_many_attempts: "error_too_many_attempts",
};

export function translate(locale: Locale, key: TranslationKey): string {
  return locale === "en" ? en[key] : vi[key];
}

export function translateAuthError(locale: Locale, code: string): string {
  const key = authErrorKeys[code];
  return translate(locale, key ?? "requestFailed");
}

export function useLocale(): Locale {
  const [locale, setCurrentLocale] = useState<Locale>("vi");

  useEffect(() => {
    const update = () => setCurrentLocale(getLocale());
    update();
    window.addEventListener("locale:change", update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener("locale:change", update);
      window.removeEventListener("storage", update);
    };
  }, []);

  return locale;
}
