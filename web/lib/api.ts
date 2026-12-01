import { API_URL } from "@/lib/api-url";
import { clearToken, getToken } from "@/lib/auth";
import type {
  ChatIn,
  DocumentOut,
  LoginIn,
  LoginOut,
  MarkdownOut,
  RegisterIn,
  StatsOut,
  UserOut,
} from "@/lib/types";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function unauthorized(): void {
  clearToken();
  if (typeof window !== "undefined") window.dispatchEvent(new Event("auth:unauthorized"));
}

async function errorFrom(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => ({}));
  return new ApiError(
    body.detail?.message ?? body.message ?? response.statusText,
    response.status,
    body.code ?? "request_failed",
  );
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      ...authHeaders(),
      ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });

  if (response.status === 401 && path !== "/auth/login" && path !== "/auth/register") unauthorized();
  if (!response.ok) throw await errorFrom(response);
  return response.json() as Promise<T>;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Request failed";
}

export const api = {
  async login(email: string, password: string): Promise<LoginOut> {
    const body: LoginIn = { email, password };
    return request<LoginOut>("/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  async register(email: string, password: string, inviteCode: string): Promise<LoginOut> {
    const body: RegisterIn = { email, password, invite_code: inviteCode };
    return request<LoginOut>("/auth/register", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  async me(): Promise<UserOut> {
    return request<UserOut>("/auth/me");
  },

  async chat(body: ChatIn, signal?: AbortSignal): Promise<Response> {
    const response = await fetch(`${API_URL}/chat`, {
      method: "POST",
      signal,
      headers: {
        ...authHeaders(),
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
    });
    if (response.status === 401) unauthorized();
    if (!response.ok) throw await errorFrom(response);
    return response;
  },

  async documents(): Promise<DocumentOut[]> {
    return request<DocumentOut[]>("/documents");
  },

  async deleteDocument(id: string): Promise<DocumentOut> {
    return request<DocumentOut>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
  },

  async retryDocument(id: string): Promise<DocumentOut> {
    return request<DocumentOut>(`/documents/${encodeURIComponent(id)}/retry`, { method: "POST" });
  },

  async markdown(id: string): Promise<MarkdownOut> {
    return request<MarkdownOut>(`/documents/${encodeURIComponent(id)}/markdown`);
  },

  async reparseDocument(id: string, backend: "markitdown" | "llamaparse"): Promise<DocumentOut> {
    return request<DocumentOut>(`/documents/${encodeURIComponent(id)}/reparse`, {
      method: "POST",
      body: JSON.stringify({ backend }),
    });
  },

  async downloadMarkdown(id: string, fallbackName: string): Promise<void> {
    const response = await fetch(
      `${API_URL}/documents/${encodeURIComponent(id)}/markdown/download`,
      { headers: authHeaders() },
    );
    if (response.status === 401) unauthorized();
    if (!response.ok) throw await errorFrom(response);
    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") ?? "";
    const name = disposition.match(/filename="([^"]+)"/)?.[1] ?? fallbackName;
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  },

  async stats(): Promise<StatsOut> {
    return request<StatsOut>("/stats");
  },

  uploadFiles(files: File[], onProgress?: (percent: number) => void): Promise<DocumentOut[]> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      for (const file of files) form.append("files", file);

      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_URL}/documents`);
      const token = getToken();
      if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100));
      };

      xhr.onerror = () => reject(new Error("Upload failed"));
      xhr.onload = () => {
        if (xhr.status === 401) unauthorized();
        let body;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = undefined;
        }
        if (xhr.status < 200 || xhr.status >= 300) {
          body ??= {};
          reject(new ApiError(body.detail?.message ?? body.message ?? xhr.statusText, xhr.status, body.code ?? "upload_failed"));
          return;
        }
        if (body === undefined) {
          reject(new ApiError("Invalid server response", xhr.status, "upload_failed"));
          return;
        }
        onProgress?.(100);
        resolve(body as DocumentOut[]);
      };

      xhr.send(form);
    });
  },
};

export { errorMessage };
