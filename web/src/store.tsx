// What several screens share: who is signed in, the cart and the conversation.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "./api";
import { Plate } from "./plates";
import type { Cart, ChatMessage, Profile } from "./types";

type Store = {
  profile: Profile | null;
  setProfile: (p: Profile | null) => void;
  cart: Cart | null;
  setItem: (dishId: string, quantity: number) => Promise<void>;
  refreshCart: () => Promise<void>;
  busy: boolean;
  messages: ChatMessage[];
  thinking: boolean;
  chatError: string | null;
  say: (text: string, spoken?: boolean) => Promise<void>;
  newChat: () => Promise<void>;
  rate: (message: ChatMessage, liked: boolean) => void;
};

/** A short buzz, on phones that have it. */
export const buzz = (ms = 10) => void navigator.vibrate?.(ms);

const Context = createContext<Store>(null!);
export const useStore = () => useContext(Context);

export function StoreProvider({ children }: { children: ReactNode }) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [ready, setReady] = useState(false);
  const [offline, setOffline] = useState(false);
  const [cart, setCart] = useState<Cart | null>(null);
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [thinking, setThinking] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [swap, setSwap] = useState<{ dishId: string; quantity: number; message: string } | null>(null);
  const talking = useRef(false);

  const refreshCart = useCallback(async () => setCart(await api.cart()), []);

  useEffect(() => {
    api.profile().then(setProfile, (e) => setOffline(e.code === "offline")).finally(() => setReady(true));
  }, []);

  // Load this person's data when they sign in, and forget it when they sign out.
  const signedIn = profile !== null;
  useEffect(() => {
    setCart(null);
    setMessages([]);
    setChatError(null);
    if (!signedIn) return;
    refreshCart().catch(() => {});
    api.chat().then(setMessages, () => {});
  }, [signedIn, refreshCart]);

  async function setItem(dishId: string, quantity: number, replace = false) {
    setBusy(true);
    buzz();
    try {
      setCart(await api.setItem(dishId, quantity, replace));
      setSwap(null);
    } catch (e) {
      if (e instanceof ApiError && e.code === "different_restaurant") setSwap({ dishId, quantity, message: cart?.restaurant_name ?? "another restaurant" });
      else setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function say(text: string, spoken = false) {
    if (talking.current) return;
    talking.current = true;
    setThinking(true);
    setChatError(null);
    const reply: ChatMessage = { role: "assistant", text: "", tools: [] };
    const show = () => setMessages((all) => [...all.slice(0, -1), { ...reply, tools: [...reply.tools] }]);
    setMessages((all) => [...all, { role: "user", text, tools: [] }, reply]);
    try {
      for await (const event of api.say(text)) {
        if (event.type === "text") reply.text += event.text;
        else if (event.type === "discard") reply.text = reply.text.slice(0, -event.text.length); // the model broke off and is asked again
        else if (event.type === "tool_call") reply.tools.push({ id: event.id, name: event.name, args: event.args });
        else if (event.type === "tool_result") {
          const i = reply.tools.findIndex((t) => t.id === event.id);
          reply.tools[i] = { ...reply.tools[i], ok: event.ok, result: event.result };
          if (event.ok && event.name === "add_to_cart") setCart(event.result);
          if (event.ok && event.name === "place_order" && event.result.order) buzz(40);
        } else if (event.type === "done") reply.trace_id = event.trace_id;
        else if (event.type === "error") setChatError(event.message);
        show();
      }
      if (spoken && reply.text) speak(reply.text);
    } catch (e) {
      setChatError((e as Error).message);
    } finally {
      if (!reply.text && !reply.tools.length) setMessages((all) => all.slice(0, -1));
      talking.current = false;
      setThinking(false);
      refreshCart().catch(() => {});
    }
  }

  function rate(message: ChatMessage, liked: boolean) {
    const mark = (value: ChatMessage["liked"]) => setMessages((all) => all.map((m) => (m.trace_id === message.trace_id ? { ...m, liked: value } : m)));
    mark(liked);
    api.rate(message.trace_id!, liked).catch(() => mark(message.liked));
  }

  async function newChat() {
    await api.newChat();
    setMessages([]);
    setChatError(null);
  }

  if (!ready) return null;
  if (offline) {
    return (
      <main className="page centre" style={{ paddingTop: 80, maxWidth: 420 }}>
        <Plate size={160} />
        <h1>You're offline</h1>
        <p className="muted">Genie needs a connection to find food and place orders.</p>
        <button className="primary" onClick={() => location.reload()}>Try again</button>
      </main>
    );
  }
  return (
    <Context.Provider value={{ profile, setProfile, cart, setItem, refreshCart, busy, messages, thinking, chatError, say, newChat, rate }}>
      {children}
      {swap && (
        <Dialog title="Start a new order?" onClose={() => setSwap(null)}>
          <p>Your order is from {swap.message}. One order can only come from one restaurant, so this will clear it.</p>
          <button className="primary" onClick={() => setItem(swap.dishId, swap.quantity, true)}>Clear it and add this</button>
          <button className="secondary" onClick={() => setSwap(null)}>Keep my order</button>
        </Dialog>
      )}
      {problem && (
        <Dialog title="That didn't work" onClose={() => setProblem(null)}>
          <p>{problem}</p>
          <button className="primary" onClick={() => setProblem(null)}>OK</button>
        </Dialog>
      )}
    </Context.Provider>
  );
}

function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => ref.current!.showModal(), []);
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <div className="stack">
        <h2>{title}</h2>
        {children}
      </div>
    </dialog>
  );
}

/** Reads a reply aloud, but only when the person spoke first. */
function speak(text: string) {
  if (!("speechSynthesis" in window)) return;
  const words = new SpeechSynthesisUtterance(text.replaceAll("₹", " rupees ").replaceAll("*", ""));
  words.lang = "en-IN";
  speechSynthesis.cancel();
  speechSynthesis.speak(words);
}
