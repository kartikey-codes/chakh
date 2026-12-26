import { Fragment, useEffect, useRef } from "react";
import { useStore } from "../store";
import type { ChatMessage, Dish, Match, Suggestion, ToolStep } from "../types";
import { Composer, dietLine, DishRow, Header, Icon, readable, rupees, Tick } from "../ui";
import { CartBar } from "./Order";
import { OrderCard } from "./Orders";

/** What one tool call did, in plain words. Built only from what the tool was asked and what it returned. */
function describe({ name, args, ok, result }: ToolStep): string {
  // Written for the model, not for the user.
  if (typeof result === "string" && result.startsWith("[needs_user_yes]")) return "Stopped to ask you first";
  if (ok === false) return typeof result === "string" ? result.replace(/^.*?\[\w+(:\w+)?\] /, "") : "That step was refused";
  const filters = [
    args.query ?? args.like ?? args.cuisine,
    args.min_spice && "spicy",
    args.max_spice != null && `spice up to ${args.max_spice}`,
    args.max_price && `under ${rupees(args.max_price)}`,
    args.max_eta_minutes && `within ${args.max_eta_minutes} min`,
    args.avoid_allergens?.length && `no ${args.avoid_allergens.map(readable).join(" or ")}`,
  ].filter(Boolean).join(", ");
  switch (name) {
    case "search_restaurants": {
      const n = result?.total_restaurants;
      return `Searched ${filters || "restaurants near you"}` + (n === undefined ? "" : `: ${n} ${n === 1 ? "restaurant" : "restaurants"}`);
    }
    case "suggest_dishes": return `Looked for dishes ${args.like ? `like ${args.like}` : "you might like"}`;
    case "get_menu": return `Read the menu${result ? ` at ${result.restaurant.name}` : ""}`;
    case "add_to_cart": {
      if (args.quantity === 0) return "Removed a dish";
      const line = result?.items.find((i: { dish_id: string }) => i.dish_id === args.dish_id);
      return line ? `Put ${line.quantity} × ${line.name} on your plate` : "Changed your plate";
    }
    case "view_cart": return "Checked your plate";
    case "preview_order": return result?.status === "needs_budget_approval" ? "This is over your limit" : "Checked the total, address and safety";
    case "place_order": return result?.status === "needs_reconfirmation" ? "Big order, so asking once more" : "Placed the order";
    case "track_order": return "Checked your order's status";
    case "cancel_order": return "Cancelled the order";
    default: return name;
  }
}

function reason(why: string): string {
  if (why === "diet") return "outside your diet";
  const [kind, allergen] = why.split(":");
  return `${kind === "unconfirmed" ? "that may contain" : "with"} ${readable(allergen)}`;
}

function hiddenLines(tools: ToolStep[]): string[] {
  const counts: Record<string, number> = {};
  for (const t of tools) for (const [why, n] of Object.entries<number>(t.result?.hidden_unsafe ?? {})) counts[why] = Math.max(counts[why] ?? 0, n);
  return Object.entries(counts).map(([why, n]) => `Left out ${n} ${n === 1 ? "dish" : "dishes"} ${reason(why)}`);
}

function Steps({ tools, open }: { tools: ToolStep[]; open: boolean }) {
  if (!tools.length) return null;
  const hidden = hiddenLines(tools);
  return (
    <details className="steps" open={open}>
      <summary>{open ? "Working on it" : `What Genie did, ${tools.length} ${tools.length === 1 ? "step" : "steps"}`}</summary>
      <ul>
        {tools.map((t, i) => <li key={i}><Tick ok={t.ok !== false} /><span>{describe(t)}</span></li>)}
        {hidden.map((h) => <li key={h}><Tick ok={false} /><span>{h}</span></li>)}
      </ul>
    </details>
  );
}

/** Up to three dishes from the last search, to add by hand. */
function dishesFrom(tools: ToolStep[]): { dish: Dish; from?: string }[] {
  const last = tools.findLast((t) => t.ok && ["search_restaurants", "suggest_dishes"].includes(t.name));
  if (!last?.result) return [];
  if (last.name === "suggest_dishes") return last.result.dishes.slice(0, 3).map((d: Suggestion) => ({ dish: d, from: d.restaurant_name }));
  const matches: Match[] = last.result.restaurants;
  const chosen = tools.filter((t) => t.ok && t.name === "add_to_cart" && t.args.quantity !== 0).map((t) => t.args.dish_id);
  const all = matches.flatMap((r) => r.top_dishes.map((dish, i) => ({ dish, from: r.name, rank: chosen.includes(dish.dish_id) ? -1 : i })));
  return all.sort((a, b) => a.rank - b.rank).slice(0, 3);
}

/** Our own group links become buttons. Any other address stays plain text, so a reply can't send anyone elsewhere. */
const linked = (text: string) => text.split(/\[?https?:\/\/[^\s/]+\/#\/group\/([\w-]+)\]?(?:\(\S*\))?/g).map((part, i) => (i % 2 ? <a key={i} className="link" href={`#/group/${part}`}>Open your group order</a> : part));

/** Genie writes plain text with the odd **bold** word. */
const formatted = (text: string) => text.split(/\*\*(.+?)\*\*/g).map((part, i) => <Fragment key={i}>{i % 2 ? <b>{linked(part)}</b> : linked(part)}</Fragment>);

function Thumbs({ message }: { message: ChatMessage }) {
  const { rate } = useStore();
  const thumb = (liked: boolean, label: string) => (
    <button className="icon" aria-label={label} aria-pressed={message.liked === liked} onClick={() => rate(message, liked)} style={{ color: message.liked === liked ? "var(--theme)" : "var(--muted)" }}>
      <Icon name={liked ? "up" : "down"} size={19} />
    </button>
  );
  return <div className="row" style={{ gap: 0, margin: "-6px 0 0 -12px" }}>{thumb(true, "Good reply")}{thumb(false, "Bad reply")}</div>;
}

function Reply({ message, live }: { message: ChatMessage; live: boolean }) {
  const placed = message.tools.find((t) => t.name === "place_order" && t.result?.order)?.result.order.order_id;
  const dishes = live || placed ? [] : dishesFrom(message.tools);
  return (
    <div className="stack">
      <Steps tools={message.tools} open={live && !message.text} />
      {message.text && <p className="reply">{formatted(message.text.trim())}</p>}
      {live && !message.text && <div className="waiting" role="status" aria-label="Genie is thinking"><i /><i /><i /></div>}
      {dishes.length > 0 && <div>{dishes.map((d) => <DishRow key={d.dish.dish_id} {...d} />)}</div>}
      {placed && <OrderCard id={placed} />}
      {!live && message.trace_id && <Thumbs message={message} />}
    </div>
  );
}

export function ChatPage() {
  const { profile, cart, messages, thinking, chatError, say, newChat } = useStore();
  const end = useRef<HTMLDivElement>(null);
  const lastText = messages.at(-1);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [lastText, chatError]);

  return (
    <>
      <Header title="Genie" note={dietLine(profile!.diet, cart?.avoid_allergens ?? profile!.allergens)} back="#/">
        {messages.length > 0 && <button className="icon" onClick={newChat} disabled={thinking} aria-label="Start a new chat"><Icon name="new" /></button>}
      </Header>
      <main className="page chat">
        {messages.length === 0 && !thinking && <p className="reply">Tell me what you feel like. A dish, a mood, a budget or how fast you need it all help.</p>}
        {messages.map((m, i) =>
          m.role === "user" ? <div key={i} className="mine">{m.text}</div> : <Reply key={i} message={m} live={thinking && i === messages.length - 1} />,
        )}
        {chatError && <p className="error" role="alert">{chatError}</p>}
        <div ref={end} style={{ scrollMarginBottom: 170 }} />
      </main>
      <div className="dock"><div>
        <CartBar />
        <Composer onSend={say} disabled={thinking} placeholder={cart?.items.length ? "Make it two, less spicy…" : "Something spicy under ₹300…"} />
      </div></div>
    </>
  );
}
