// Small shared pieces: icons, dish rows, steppers and the message box.
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { Plate } from "./plates";
import { useStore } from "./store";
import type { Dish } from "./types";

const PATHS = {
  back: "M15 5l-7 7 7 7",
  chat: "M4 5h16v11H11l-5 4v-4H4z",
  search: "M17.5 11a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0zM16 16l4.5 4.5",
  orders: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  you: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM4 21c1-5 4-7 8-7s7 2 8 7",
  pin: "M12 21s7-6.2 7-11.500A7 7 0 0 0 5 9.500C5 14.8 12 21 12 21zM14.5 9.500a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
  mic: "M9 6a3 3 0 0 1 6 0v5a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v3",
  send: "M12 20V4M5 11l7-7 7 7",
  new: "M12 5v14M5 12h14",
};

export function Icon({ name, size = 24 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const readable = (allergen: string) => allergen.replace("_", " ");
export const clock = (iso: string | number) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

const DIETS: Record<string, string> = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Eats everything" };
export const dietName = (diet: string) => DIETS[diet] ?? diet;
export const dietLine = (diet: string, avoid: string[]) => [dietName(diet), ...avoid.map((a) => `no ${readable(a)}`)].join(", ");

/** The green, amber or red mark Indian food packets carry. */
export function VegMark({ type }: { type: Dish["veg_type"] }) {
  const colour = { veg: "var(--veg)", egg: "var(--egg)", nonveg: "var(--blocked)" }[type];
  const label = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" }[type];
  return (
    <svg width="16" height="16" viewBox="0 0 22 22" role="img" aria-label={label}>
      <rect x="1.5" y="1.5" width="19" height="19" rx="3" fill="#fff" stroke={colour} strokeWidth="2.5" />
      {type === "nonveg" ? <path d="M11 5.500l5.5 10h-11z" fill={colour} /> : <circle cx="11" cy="11" r="5" fill={colour} />}
    </svg>
  );
}

export function Tick({ ok = true }: { ok?: boolean }) {
  return (
    <svg width="18" height="18" viewBox="0 0 22 22" aria-hidden="true">
      <circle cx="11" cy="11" r="11" fill={ok ? "var(--theme)" : "var(--blocked)"} />
      <path d={ok ? "M6 11l4 4 6-8" : "M6 11h10"} fill="none" stroke="#fff" strokeWidth="2.5" />
    </svg>
  );
}

export function Rating({ value }: { value: number }) {
  return (
    <span className="row" style={{ gap: 3, fontWeight: 600, display: "inline-flex" }} aria-label={`Rated ${value}`}>
      <svg width="13" height="13" viewBox="0 0 20 20" aria-hidden="true">
        <path d="M10 1l2.8 5.9 6.4.8-4.7 4.4 1.2 6.400L10 15.400l-5.7 3.1 1.2-6.400L.8 7.700l6.4-.8z" fill="currentColor" />
      </svg>
      {value}
    </span>
  );
}

/** "Add", which turns into − 1 + once the dish is in the cart. */
export function AddButton({ dishId, name }: { dishId: string; name: string }) {
  const { cart, setItem, busy } = useStore();
  const quantity = cart?.items.find((i) => i.dish_id === dishId)?.quantity ?? 0;
  if (!quantity) {
    return (
      <button className="add" disabled={busy} onClick={() => setItem(dishId, 1)} aria-label={`Add ${name}`}>
        Add
      </button>
    );
  }
  return (
    <div className="stepper" role="group" aria-label={`Quantity of ${name}`}>
      <button disabled={busy} onClick={() => setItem(dishId, quantity - 1)} aria-label="One less">−</button>
      <span aria-live="polite">{quantity}</span>
      <button disabled={busy} onClick={() => setItem(dishId, quantity + 1)} aria-label="One more">+</button>
    </div>
  );
}

export function DishRow({ dish, from, because }: { dish: Dish; from?: string; because?: string }) {
  return (
    <div className={`item ${dish.orderable ? "" : "off"}`}>
      <Plate of={dish.name} size={68} />
      <div className="grow">
        <div className="row small muted" style={{ gap: 6 }}>
          <VegMark type={dish.veg_type} />
          {dish.spice_level ? `Spice ${dish.spice_level} of 5` : "Not spicy"}
        </div>
        <div className="name" style={{ marginTop: 3 }}>{dish.name}</div>
        {(from || because) && <div className="small muted">{[from, because].filter(Boolean).join(", ")}</div>}
        <div style={{ marginTop: 3, fontSize: 15 }}>
          <b>{rupees(dish.price)}</b> {dish.eta_minutes && <span className="muted">in {dish.eta_minutes} min</span>}
        </div>
        {!dish.orderable && <div className="small error">{dish.not_orderable_reason}</div>}
      </div>
      {dish.orderable && <AddButton dishId={dish.dish_id} name={dish.name} />}
    </div>
  );
}

const Speech = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;

/** The message box, with voice input where the browser has it. */
export function Composer({ onSend, hero, placeholder, disabled }: { onSend: (text: string, spoken: boolean) => void; hero?: boolean; placeholder: string; disabled?: boolean }) {
  const [text, setText] = useState("");
  const [listening, setListening] = useState(false);
  const recogniser = useRef<any>(null);

  function send(event: FormEvent) {
    event.preventDefault();
    if (!text.trim() || disabled) return;
    onSend(text.trim(), false);
    setText("");
  }

  function listen() {
    if (listening) return recogniser.current.stop();
    const r = (recogniser.current = new Speech());
    r.lang = "en-IN"; // also understands everyday Hinglish
    r.interimResults = true;
    r.onresult = (e: any) => {
      const heard = Array.from(e.results, (result: any) => result[0].transcript).join("");
      setText(heard);
      if (e.results[e.results.length - 1].isFinal) {
        setText("");
        onSend(heard, true);
      }
    };
    r.onend = () => setListening(false);
    r.onerror = () => setListening(false);
    r.start();
    setListening(true);
  }

  return (
    <form className={`composer ${hero ? "hero" : ""}`} onSubmit={send}>
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder={listening ? "Listening…" : placeholder} aria-label="Message Genie" maxLength={1000} enterKeyHint="send" />
      {Speech && (
        <button type="button" className={`icon ${listening ? "listening" : ""}`} onClick={listen} disabled={disabled} aria-label={listening ? "Stop listening" : "Speak"} aria-pressed={listening}>
          <Icon name="mic" size={22} />
        </button>
      )}
      <button className="icon send" aria-label="Send" disabled={disabled}>
        <Icon name="send" size={22} />
      </button>
    </form>
  );
}

export function Header({ title, note, back, children }: { title: string; note?: ReactNode; back: string; children?: ReactNode }) {
  return (
    <header className="top lined">
      <a className="icon" href={back} aria-label="Back"><Icon name="back" /></a>
      <div className="grow">
        <h1>{title}</h1>
        {note && <div className="small muted">{note}</div>}
      </div>
      {children}
    </header>
  );
}
