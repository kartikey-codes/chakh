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
  up: "M7 11v9H4v-9zM7 11l4-8c1.600 0 2.500 1 2.500 2.500V9H19a1.500 1.500 0 0 1 1.500 1.800l-1.300 7.700A1.800 1.800 0 0 1 17.400 20H7",
  down: "M17 13V4h3v9zM17 13l-4 8c-1.600 0-2.500-1-2.500-2.500V15H5a1.500 1.500 0 0 1-1.500-1.800l1.300-7.700A1.800 1.800 0 0 1 6.600 4H17",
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

/** "Add", which turns into − 1 + once there is one. */
export function Stepper({ name, quantity, busy, onChange }: { name: string; quantity: number; busy: boolean; onChange: (quantity: number) => void }) {
  if (!quantity) {
    return (
      <button className="add" disabled={busy} onClick={() => onChange(1)} aria-label={`Add ${name}`}>
        Add
      </button>
    );
  }
  return (
    <div className="stepper" role="group" aria-label={`Quantity of ${name}`}>
      <button disabled={busy} onClick={() => onChange(quantity - 1)} aria-label="One less">−</button>
      <span aria-live="polite">{quantity}</span>
      <button disabled={busy} onClick={() => onChange(quantity + 1)} aria-label="One more">+</button>
    </div>
  );
}

/** The stepper for this person's own cart. */
export function AddButton({ dishId, name }: { dishId: string; name: string }) {
  const { cart, setItem, busy } = useStore();
  const quantity = cart?.items.find((i) => i.dish_id === dishId)?.quantity ?? 0;
  return <Stepper name={name} quantity={quantity} busy={busy} onChange={(n) => setItem(dishId, n)} />;
}

/** Something this person avoids may be in the dish. They may still choose it. */
export const Warning = ({ text }: { text?: string | null }) => (text ? <div className="small warning"><b>Please note:</b> {text}</div> : null);

/** `action` replaces the button that adds to the person's own cart. */
export function DishRow({ dish, from, because, action }: { dish: Dish; from?: string; because?: string; action?: ReactNode }) {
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
        {dish.orderable && <Warning text={dish.warning} />}
      </div>
      {action !== undefined ? action : dish.orderable && <AddButton dishId={dish.dish_id} name={dish.name} />}
    </div>
  );
}

const ALLERGENS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"];

/** What someone eats and must never be given. Used for profiles and for friends joining a group order. */
export function FoodRules<T extends { diet: string; allergens: string[] }>({ value, onChange }: { value: T; onChange: (v: T) => void }) {
  const set = (change: { diet?: string; allergens?: string[] }) => onChange({ ...value, ...change });
  const others = value.allergens.filter((a) => !ALLERGENS.includes(a));
  const [other, setOther] = useState(others.join(", "));

  const toggle = (a: string) =>
    set({ allergens: value.allergens.includes(a) ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] });

  return (
    <>
      <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
        <legend style={{ fontWeight: 600, marginBottom: 6 }}>I eat</legend>
        <div className="chips">
          {["veg", "jain", "eggetarian", "nonveg"].map((d) => (
            <button type="button" key={d} className={`chip ${value.diet === d ? "on" : ""}`} aria-pressed={value.diet === d} onClick={() => set({ diet: d })}>
              {d === "nonveg" ? "Everything" : dietName(d)}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
        <legend style={{ fontWeight: 600, marginBottom: 6 }}>Never give me</legend>
        <div className="chips">
          {ALLERGENS.map((a) => (
            <button type="button" key={a} className={`chip ${value.allergens.includes(a) ? "on" : ""}`} aria-pressed={value.allergens.includes(a)} onClick={() => toggle(a)}>
              {readable(a)}
            </button>
          ))}
        </div>
      </fieldset>
      <label>
        Anything else to avoid
        <input
          className="field"
          placeholder="fish, mustard"
          value={other}
          onChange={(e) => {
            setOther(e.target.value);
            const words = e.target.value.split(",").map((w) => w.trim()).filter(Boolean);
            set({ allergens: [...value.allergens.filter((a) => ALLERGENS.includes(a)), ...words] });
          }}
        />
        <small>Restaurants don't label these, so Genie can only go by dish names.</small>
      </label>
    </>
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

export function Header({ title, note, back, children }: { title: string; note?: ReactNode; back?: string; children?: ReactNode }) {
  return (
    <header className="top lined">
      {back ? <a className="icon" href={back} aria-label="Back"><Icon name="back" /></a> : <span style={{ width: 12 }} />}
      <div className="grow">
        <h1>{title}</h1>
        {note && <div className="small muted">{note}</div>}
      </div>
      {children}
    </header>
  );
}
