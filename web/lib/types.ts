export type BodyUploadDocumentsDocumentsPost = {
  files: string[];
};

export type ChatIn = {
  question: string;
  history?: Turn[];
  k?: number;
};

export type DocumentOut = {
  id: string;
  filename: string;
  ext: string;
  size_bytes: number;
  n_pages?: (number | null);
  n_chunks?: (number | null);
  status: string;
  error?: (string | null);
  parser?: (string | null);
  parser_note?: (string | null);
  sample?: boolean;
  uploaded_at: string;
};

export type HTTPValidationError = {
  detail?: ValidationError[];
};

export type LoginIn = {
  password: string;
};

export type LoginOut = {
  token: string;
};

export type MarkdownOut = {
  text: string;
  truncated?: boolean;
  parser?: (string | null);
  parser_note?: (string | null);
};

export type ReparseIn = {
  backend: "markitdown" | "llamaparse";
};

export type StatsOut = {
  documents_ready: number;
  chunks: number;
  chat_model: string;
  embed_model: string;
  calls_today: number;
  call_limit: number;
};

export type Turn = {
  role: "user" | "assistant";
  content: string;
};

export type ValidationError = {
  loc: Array<(string | number)>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
};
