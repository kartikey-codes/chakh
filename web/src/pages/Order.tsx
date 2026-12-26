// Checking an order and saying yes to it.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Plate } from "../plates";
import { buzz, useStore } from "../store";
import type { Preview } from "../types";
import { AddButton, Header, Tick, Warning, rupees } from "../ui";

/** The bar that follows the cart around on phones. */
export function CartBar({ docked }: { docked?: boolean }) {
  const { cart } = useStore();
  if (!cart?.items.length) return null;
  const count = cart.items.reduce((n, i) => n + i.quantity, 0);
  const bar = (
    <a className="cartbar phone-only" href="#/order">
      <Plate of={cart.items[0].name} size={50} />
      <span className="grow">
        <b style={{ fontSize: 17 }}>{count} {count === 1 ? "dish" : "dishes"}, {rupees(cart.total)}</b>
        <br />
        <span className="small">{cart.restaurant_name}</span>
      </span>
      <b style={{ fontSize: 17 }}>Review order</b>
    </a>
  );
  return docked ? <div className="phone-only" style={{ position: "sticky", bottom: 78, padding: "0 16px 12px", zIndex: 1 }}>{bar}</div> : bar;
}

export function OrderPage() {
  return (
    <>
      <Header title="Check your order" note="Nothing is placed yet" back="#/chat" />
      <main className="page" style={{ maxWidth: 520 }}><OrderPanel start /></main>
    </>
  );
}

/** Seconds left until a time, updated every second. */
export function useSecondsLeft(until: string | null): number {
  const left = () => (until ? Math.max(0, Math.round((Date.parse(until) - Date.now()) / 1000)) : 0);
  const [seconds, setSeconds] = useState(left);
  useEffect(() => {
    setSeconds(left());
    const timer = setInterval(() => setSeconds(left()), 1000);
    return () => clearInterval(timer);
  }, [until]);
  return seconds;
}

/** On phones this is its own page and checks the order at once. On wide screens it sits beside every page. */
export function OrderPanel({ start = false }: { start?: boolean }) {
  const { cart, refreshCart, profile } = useStore();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [again, setAgain] = useState<{ id: string; expires: string } | null>(null); // the second ask on big orders
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const check = useCallback(async (approved?: number) => {
    setBusy(true);
    setError("");
    setAgain(null);
    try {
      setPreview(await api.preview(approved));
    } catch (e) {
      setPreview(null);
      if ((e as ApiError).code !== "empty_cart") setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  // Any change to the cart or profile makes an old preview useless, so drop it.
  const contents = JSON.stringify([cart?.items, profile]);
  const hasItems = !!cart?.items.length;
  useEffect(() => {
    setPreview(null);
    setAgain(null);
    setError("");
    if (start && hasItems) check();
  }, [contents, start, hasItems, check]);

  const seconds = useSecondsLeft(again?.expires ?? preview?.expires_at ?? null);

  async function place(id: string) {
    setBusy(true);
    setError("");
    try {
      const result = await api.place(id);
      if (result.order) {
        buzz(40);
        location.hash = `#/orders/${result.order.order_id}`;
        await refreshCart();
      } else setAgain({ id: result.confirmation_id!, expires: result.expires_at! });
    } catch (e) {
      setPreview(null);
      setAgain(null);
      setError((e as Error).message);
      refreshCart();
    } finally {
      setBusy(false);
    }
  }

  if (!cart) return null;
  if (!hasItems) {
    return (
      <div className="centre" style={{ paddingTop: 32 }}>
        <Plate size={160} />
        <h2>Your plate is empty</h2>
        <p className="muted">Tell Genie what you feel like, or add a dish yourself.</p>
      </div>
    );
  }

  const over = cart.budget !== null && cart.total > cart.budget;
  const id = again?.id ?? preview?.confirmation_id;
  return (
    <div>
      {!start && <><h2 style={{ fontSize: 24 }}>Your order</h2><p className="muted">Nothing is placed yet</p></>}
      <div className="centre" style={{ margin: "14px 0" }}><Plate of={cart.items[0].name} size={start ? 190 : 170} /></div>
      {cart.items.map((i) => (
        <div className="item" key={i.dish_id}>
          <div className="grow">
            <div className="name">{i.name}</div>
            <div className="small muted">{i.quantity > 1 ? `${rupees(i.price)} each, ${rupees(i.line_total)}` : rupees(i.price)}</div>
            {i.problem && <div className="small error">{i.problem}</div>}
            <Warning text={i.warning} />
          </div>
          <AddButton dishId={i.dish_id} name={i.name} />
        </div>
      ))}
      <dl className="facts" style={{ margin: 0, borderTop: "1px solid var(--line)" }}>
        <div><dt>From</dt><dd>{cart.restaurant_name}</dd></div>
        <div><dt>To</dt><dd>{profile!.address}</dd></div>
        <div><dt>Arrives in</dt><dd>about {cart.eta_minutes} min</dd></div>
        {cart.budget !== null && (
          <div><dt>Your budget</dt><dd className={over ? "error" : ""}>{rupees(cart.budget)}, {rupees(Math.abs(cart.budget - cart.total))} {over ? "over" : "to spare"}</dd></div>
        )}
      </dl>
      {cart.taste_test.length > 0 && (
        <section className="notice small" style={{ marginTop: 12 }}>
          <b>Genie's taste test</b>
          {cart.taste_test.map((t) => (
            <div key={t.allergen} className="row" style={{ gap: 8, marginTop: 6 }}><Tick ok={t.result === "not_listed"} /><span>{t.note[0].toUpperCase() + t.note.slice(1)}.</span></div>
          ))}
          <div style={{ marginTop: 6 }}>Kitchens are shared. If your allergy is severe, call the restaurant.</div>
        </section>
      )}
      <div className="total"><span className="big" style={{ fontSize: 20 }}>Total</span><span className="big">{rupees(cart.total)}</span></div>
      {error && <p className="error" role="alert" style={{ marginBottom: 12 }}>{error}</p>}

      <div className="stack">
        {again && seconds > 0 && <p className="notice" role="status">This is a big order. Please confirm {rupees(cart.total)} once more.</p>}
        {id && seconds > 0 ? (
          <>
            <button className="primary" disabled={busy} onClick={() => place(id)}>{again ? `Yes, ${rupees(cart.total)} is right` : "Yes, place order"}</button>
            <p className="small muted" style={{ textAlign: "center" }}>Sealed for {Math.floor(seconds / 60)} min {seconds % 60} s. Any change breaks the seal.</p>
          </>
        ) : preview?.status === "needs_budget_approval" ? (
          <button className="primary" disabled={busy} onClick={() => check(cart.total)}>Go over my budget this time</button>
        ) : (
          <button className="primary" disabled={busy || cart.items.some((i) => i.problem)} onClick={() => check()}>{id ? "Check it again" : "Check this order"}</button>
        )}
      </div>
    </div>
  );
}
