// Every call to the server goes through this file.
import type { Cart, ChatEvent, ChatMessage, Menu, Order, Placed, Preview, Profile, SearchResult, Suggestions } from "./types";

// Empty on the web, where the server also serves this page. A phone app sets VITE_API_URL to the live server.
const BASE = import.meta.env.VITE_API_URL ?? "";
const IN_APP = BASE !== "";
const TOKEN = "twiggy_session";

export class ApiError extends Error {
  constructor(public code: string, message: string) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  // Browsers use a cookie that page scripts can't read. A phone app can't, so it keeps a token instead.
  const token = IN_APP && localStorage.getItem(TOKEN);
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${BASE}/api${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("offline", "Can't reach Chakh. Check your connection and try again.");
  }
  if (response.ok) return response;
  // The session ended while the app was open: start again at the login screen.
  if (response.status === 401 && !path.startsWith("/auth") && path !== "/profile") location.reload();
  const problem = await response.json().catch(() => ({}));
  const invalid = Array.isArray(problem.detail) ? problem.detail[0]?.msg.replace("Value error, ", "") : undefined;
  throw new ApiError(problem.code ?? String(response.status), problem.message ?? invalid ?? "Something went wrong. Try again.");
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await request(method, path, body);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Reads a stream of server-sent events. fetch is used because EventSource can't send a token or a body. */
async function* events<T>(method: string, path: string, body?: unknown): AsyncGenerator<T> {
  const reader = (await request(method, path, body)).body!.pipeThrough(new TextDecoderStream()).getReader();
  let text = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      const parts = (text + value).split("\n\n");
      text = parts.pop()!;
      for (const part of parts) if (part.startsWith("data: ")) yield JSON.parse(part.slice(6));
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

type Session = { profile: Profile; session_token: string | null };

function remember({ profile, session_token }: Session): Profile {
  if (session_token) localStorage.setItem(TOKEN, session_token);
  return profile;
}

const query = (params: Record<string, string | number | boolean | undefined>) =>
  new URLSearchParams(Object.entries(params).flatMap(([k, v]) => (v ? [[k, String(v)]] : [])));

export const api = {
  signup: (email: string, password: string, profile: Profile) =>
    call<Session>("POST", "/auth/signup", { email, password, profile, in_app: IN_APP }).then(remember),
  login: (email: string, password: string) =>
    call<Session>("POST", "/auth/login", { email, password, in_app: IN_APP }).then(remember),
  logout: () => call<void>("POST", "/auth/logout").finally(() => localStorage.removeItem(TOKEN)),
  profile: () => call<Profile>("GET", "/profile"),
  saveProfile: (profile: Profile) => call<Profile>("PUT", "/profile", profile),
  mcpToken: () => call<{ token: string; expires_at: string }>("POST", "/mcp-token"),

  search: (params: { q?: string; cuisine?: string; max_price?: number; max_eta_minutes?: number; sort_by?: string; limit?: number }) =>
    call<SearchResult>("GET", `/restaurants?${query(params)}`),
  menu: (id: string) => call<Menu>("GET", `/restaurants/${id}/menu`),
  suggestions: () => call<Suggestions>("GET", "/suggestions?limit=3"),

  cart: () => call<Cart>("GET", "/cart"),
  setItem: (dish_id: string, quantity: number, replace_cart = false) =>
    call<Cart>("PUT", "/cart/items", { dish_id, quantity, replace_cart }),
  preview: (approved_total?: number) => call<Preview>("POST", "/orders/preview", { approved_total }),
  place: (confirmation_id: string) => call<Placed>("POST", "/orders", { confirmation_id }),
  orders: () => call<Order[]>("GET", "/orders"),
  cancel: (id: string) => call<Order>("POST", `/orders/${id}/cancel`),
  schedule: (id: string) => call<Order["history"]>("GET", `/orders/${id}/schedule`),
  follow: (id: string) => events<Order>("GET", `/orders/${id}/events`),

  chat: () => call<ChatMessage[]>("GET", "/chat"),
  newChat: () => call<void>("DELETE", "/chat"),
  say: (message: string) => events<ChatEvent>("POST", "/chat", { message }),
};
