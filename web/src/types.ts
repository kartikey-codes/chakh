// The shapes the server sends. They mirror backend/app/schemas.py.
export type Profile = {
  name: string;
  diet: string;
  allergens: string[];
  city: string;
  budget: number | null;
  address: string;
  lat?: number | null;
  lng?: number | null;
};

export type Dish = {
  dish_id: string;
  name: string;
  price: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  warning?: string | null;
  rating: number;
  eta_minutes: number | null;
  orderable: boolean;
  not_orderable_reason: string | null;
};

export type Restaurant = {
  restaurant_id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  open_hours: string;
  distance_km: number;
};

export type Match = Restaurant & { eta_minutes: number; matching_dish_count: number; top_dishes: Dish[] };
export type SearchResult = { restaurants: Match[]; total_restaurants: number; hidden_unsafe: Record<string, number>; notes: string[] };
export type Menu = { restaurant: Restaurant; dishes: Dish[]; notes: string[] };
export type Suggestion = Dish & { restaurant_id: string; restaurant_name: string; because: string };
export type Suggestions = { based_on: string; dishes: Suggestion[]; notes: string[] };

export type Line = { dish_id: string; name: string; price: number; quantity: number; line_total: number; problem: string | null; warning?: string | null };
export type Cart = {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: Line[];
  total: number;
  eta_minutes: number | null;
  avoid_allergens: string[];
  taste_test: { allergen: string; result: "not_listed" | "labelled" | "unconfirmed" | "no_label_exists"; note: string }[];
  budget: number | null;
  notes: string[];
};
export type Preview = {
  status: "ready" | "needs_budget_approval";
  confirmation_id: string | null;
  expires_at: string | null;
  cart: Cart;
  delivery_address: string;
};
export type Order = {
  order_id: string;
  status: string;
  restaurant_name: string;
  items: Line[];
  total: number;
  delivery_address: string;
  eta_minutes: number;
  placed_at: string;
  history: { status: string; at: string }[];
  can_cancel: boolean;
  group_code: string | null;
};
export type Placed = { status: "placed" | "needs_reconfirmation"; order: Order | null; confirmation_id: string | null; expires_at: string | null };

export type ToolStep = { id?: string; name: string; args: Record<string, any>; ok?: boolean; result?: any };
export type ChatMessage = { role: "user" | "assistant"; text: string; tools: ToolStep[]; trace_id?: string | null; liked?: boolean | null };
export type ChatEvent =
  | { type: "text"; text: string }
  | { type: "discard"; text: string }
  | { type: "tool_call"; id: string; name: string; args: Record<string, any> }
  | { type: "tool_result"; id: string; name: string; ok: boolean; result: any }
  | { type: "error"; message: string }
  | { type: "done"; waiting_for_yes: boolean; trace_id: string | null };

export type Fact = { id: number; subject: string; predicate: string; object: string; source: string; in_use: boolean };
export type Kitchen = { can_review: boolean; facts_in_use: number; waiting: Fact[]; sourced: Fact[] };

export type GroupLine = Line & { added_by: string; mine: boolean };
export type GroupPerson = { id: number; name: string; is_host: boolean; ready: boolean; items: GroupLine[]; owes: number };
export type Group = {
  code: string;
  status: "open" | "placed" | "cancelled" | "expired";
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  host_name: string;
  people: number;
  expires_at: string;
  me: { id: number; name: string; is_host: boolean; ready: boolean; diet: string; allergens: string[]; not_for_you: string[] } | null;
  members: GroupPerson[];
  shared: GroupLine[];
  total: number;
  order: { status: string; placed_at: string; eta_minutes: number } | null;
  order_id: string | null;
};
