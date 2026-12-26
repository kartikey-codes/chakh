// Every call to the server goes through this file.
import type { Cart, ChatEvent, ChatMessage, Group, Kitchen, Menu, Order, Placed, Preview, Profile, SearchResult, Suggestions } from "./types";

export class ApiError extends Error {
  constructor(public code: string, message: string) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("offline", "Can't reach Chakh. Check your connection and try again.");
  }
  if (response.ok) return response;
  // The session ended while the app was open: start again at the login screen.
  if (response.status === 401 && !path.startsWith("/auth") && !path.startsWith("/groups/") && path !== "/profile") location.reload();
  const problem = await response.json().catch(() => ({}));
  const invalid = Array.isArray(problem.detail) ? problem.detail[0]?.msg.replace("Value error, ", "") : undefined;
  throw new ApiError(problem.code ?? String(response.status), problem.message ?? invalid ?? "Something went wrong. Try again.");
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await request(method, path, body);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Reads a stream of server-sent events. fetch is used because EventSource can't send a body. */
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

type Session = { profile: Profile };
type FoodProfile = Pick<Profile, "name" | "diet" | "allergens">;

const query = (params: Record<string, string | number | boolean | undefined>) =>
  new URLSearchParams(Object.entries(params).flatMap(([k, v]) => (v ? [[k, String(v)]] : [])));

export const api = {
  signup: (email: string, password: string, profile: Profile) =>
    call<Session>("POST", "/auth/signup", { email, password, profile }).then((s) => s.profile),
  login: (email: string, password: string) =>
    call<Session>("POST", "/auth/login", { email, password }).then((s) => s.profile),
  logout: () => call<void>("POST", "/auth/logout"),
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
  follow: (id: string) => events<Order>("GET", `/orders/${id}/events`),

  startGroup: (restaurant_id: string) => call<Group>("POST", "/groups", { restaurant_id }),
  myGroup: () => call<Group | null>("GET", "/groups/mine"),
  group: (code: string) => call<Group>("GET", `/groups/${code}`),
  joinGroup: (code: string, me: FoodProfile) => call<Group>("POST", `/groups/${code}/join`, me),
  updateGroupMe: (code: string, me: FoodProfile) => call<Group>("PUT", `/groups/${code}/me`, me),
  groupMenu: (code: string) => call<Menu>("GET", `/groups/${code}/menu`),
  setGroupItem: (code: string, dish_id: string, quantity: number, shared: boolean) =>
    call<Group>("PUT", `/groups/${code}/items`, { dish_id, quantity, shared }),
  groupReady: (code: string, ready: boolean) => call<Group>("PUT", `/groups/${code}/ready`, { ready }),
  leaveGroup: (code: string, member: number) => call<Group>("DELETE", `/groups/${code}/members/${member}`),
  previewGroup: (code: string, approved_total?: number) => call<Preview>("POST", `/groups/${code}/preview`, { approved_total }),
  cancelGroup: (code: string) => call<Group>("POST", `/groups/${code}/cancel`),

  kitchen: () => call<Kitchen>("GET", "/kitchen"),
  decideFact: (id: number, approve: boolean) => call<Kitchen>("POST", `/kitchen/facts/${id}`, { approve }),

  chat: () => call<ChatMessage[]>("GET", "/chat"),
  newChat: () => call<void>("DELETE", "/chat"),
  rate: (trace_id: string, liked: boolean) => call<void>("POST", "/chat/feedback", { trace_id, liked }),
  say: (message: string) => events<ChatEvent>("POST", "/chat", { message }),
};
