import { useEffect, useState } from "react";
import { api } from "../api";
import { orderCancelled } from "../native";
import { Plate, PlateWithSteps } from "../plates";
import type { Order } from "../types";
import { clock, Header, rupees, Tick } from "../ui";

const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const NAMES: Record<string, string> = { PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Preparing", OUT_FOR_DELIVERY: "On the way", DELIVERED: "Delivered", CANCELLED: "Cancelled" };
const HEADLINES: Record<string, string> = {
  PLACED: "Waiting for the restaurant",
  ACCEPTED: "The restaurant has your order",
  PREPARING: "Your food is being made",
  OUT_FOR_DELIVERY: "Your food is on its way",
  DELIVERED: "Delivered. Enjoy!",
  CANCELLED: "This order was cancelled",
};

/** Follows one order live. The server pushes each change. */
export function useLiveOrder(id: string): { order: Order | null; error: string; setOrder: (o: Order) => void } {
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    (async () => {
      // Reconnect if the connection drops while the order is still moving.
      for (let finished = false; current && !finished; ) {
        try {
          for await (const update of api.follow(id)) {
            if (!current) return;
            setOrder(update);
            if (update.status === "CANCELLED") orderCancelled(id);
            setError("");
            finished = ["DELIVERED", "CANCELLED"].includes(update.status);
          }
        } catch (e) {
          if (current) setError((e as Error).message);
          if ((e as { code?: string }).code !== "offline") return;
        }
        if (!finished) await new Promise((r) => setTimeout(r, 3000));
      }
    })();
    return () => { current = false; };
  }, [id]);
  return { order, error, setOrder };
}

export const stepsDone = (o: Order) => o.history.filter((h) => h.status !== "CANCELLED").length;

/** A small live card for the chat. */
export function OrderCard({ id }: { id: string }) {
  const { order } = useLiveOrder(id);
  if (!order) return null;
  return (
    <a className="item notice" style={{ border: 0, padding: 12 }} href={`#/orders/${id}`}>
      <Plate of={order.items[0].name} size={56} />
      <div className="grow" role="status">
        <div className="name">{HEADLINES[order.status]}</div>
        <div className="small">{order.restaurant_name}, {rupees(order.total)}</div>
      </div>
      <b style={{ color: "var(--theme)" }}>Track</b>
    </a>
  );
}

export function Track({ id }: { id: string }) {
  const { order, error, setOrder } = useLiveOrder(id);
  const [problem, setProblem] = useState("");
  if (!order) return <><Header title="Your order" back="#/orders" /><main className="page">{error && <p className="error" role="alert">{error}</p>}</main></>;

  const cancelled = order.status === "CANCELLED";
  const steps = cancelled ? order.history.map((h) => h.status) : STEPS;
  return (
    <>
      <Header title="Your order" note={`From ${order.restaurant_name}`} back="#/orders" />
      <main className="page stack" style={{ gap: 20, maxWidth: 520 }}>
        <div className="centre">
          <PlateWithSteps of={order.items[0].name} done={stepsDone(order)} label={`${NAMES[order.status]}, step ${stepsDone(order)} of 5`} />
          <h2 style={{ fontSize: 28 }} role="status">{HEADLINES[order.status]}</h2>
          {!cancelled && order.status !== "DELIVERED" && <p className="muted">Estimated by {clock(Date.parse(order.placed_at) + order.eta_minutes * 60000)}</p>}
        </div>
        <ol className="timeline">
          {steps.map((s) => {
            const done = order.history.find((h) => h.status === s);
            return (
              <li key={s} className={s === order.status ? "now" : done ? "" : "muted"}>
                {done ? <Tick ok={s !== "CANCELLED"} /> : <span style={{ width: 18, height: 18, borderRadius: "50%", border: "2px solid #8A9694" }} />}
                <span className="grow">{NAMES[s]}</span>
                {done && <span>{clock(done.at)}</span>}
              </li>
            );
          })}
        </ol>
        <dl className="facts" style={{ margin: 0 }}>
          {order.items.map((i) => <div key={i.dish_id}><dt>{i.quantity} × {i.name}</dt><dd>{rupees(i.line_total)}</dd></div>)}
          <div><dt>Total</dt><dd>{rupees(order.total)}</dd></div>
          <div><dt>To</dt><dd>{order.delivery_address}</dd></div>
          <div><dt>Order number</dt><dd>{order.order_id}</dd></div>
        </dl>
        {problem && <p className="error" role="alert">{problem}</p>}
        {order.can_cancel && <button className="secondary" onClick={() => api.cancel(id).then((o) => { setOrder(o); orderCancelled(id); }, (e) => setProblem(e.message))}>Cancel order</button>}
      </main>
    </>
  );
}

export function Orders() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.orders().then(setOrders, (e) => setError(e.message)); }, []);
  return (
    <main className="page stack">
      <h1>Orders</h1>
      {error && <p className="error" role="alert">{error}</p>}
      {orders?.length === 0 && <div className="centre" style={{ paddingTop: 32 }}><Plate size={160} /><h2>No orders yet</h2><a className="link" href="#/">Ask Genie for something</a></div>}
      <div>
        {orders?.map((o) => (
          <a key={o.order_id} className="item" href={`#/orders/${o.order_id}`}>
            <Plate of={o.items[0].name} size={60} />
            <div className="grow">
              <div className="name">{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</div>
              <div className="small muted">{o.restaurant_name}, {new Date(o.placed_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</div>
            </div>
            <div style={{ textAlign: "right", fontSize: 15 }}><b>{rupees(o.total)}</b><div className="muted">{NAMES[o.status]}</div></div>
          </a>
        ))}
      </div>
    </main>
  );
}
