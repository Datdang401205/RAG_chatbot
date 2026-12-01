const TOKEN_KEY = "rag_token";
const USER_KEY = "rag_user";
let memoryToken = "";
let memoryUserEmail = "";

function storage(): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  memoryToken = token;
  storage()?.setItem(TOKEN_KEY, token);
}

export function getToken(): string {
  if (memoryToken) return memoryToken;
  memoryToken = storage()?.getItem(TOKEN_KEY) ?? "";
  return memoryToken;
}

export function setUserEmail(email: string): void {
  memoryUserEmail = email;
  storage()?.setItem(USER_KEY, email);
}

export function getUserEmail(): string {
  if (memoryUserEmail) return memoryUserEmail;
  memoryUserEmail = storage()?.getItem(USER_KEY) ?? "";
  return memoryUserEmail;
}

export function clearUserEmail(): void {
  memoryUserEmail = "";
  storage()?.removeItem(USER_KEY);
}

export function clearToken(): void {
  memoryToken = "";
  memoryUserEmail = "";
  const store = storage();
  store?.removeItem(TOKEN_KEY);
  store?.removeItem(USER_KEY);
}

export function clearSession(): void {
  clearToken();
}
