const TOKEN_KEY = "rag_token";
let memoryToken = "";

export function setToken(token: string): void {
  memoryToken = token;
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function getToken(): string {
  if (memoryToken) return memoryToken;
  memoryToken = sessionStorage.getItem(TOKEN_KEY) ?? "";
  return memoryToken;
}

export function clearToken(): void {
  memoryToken = "";
  sessionStorage.removeItem(TOKEN_KEY);
}
