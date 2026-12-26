import { useEffect, useState } from "react";
import { api } from "../api";
import { useStore } from "../store";
import type { Menu } from "../types";
import { DishRow, Header, Rating } from "../ui";
import { CartBar } from "./Order";

export function MenuPage({ id }: { id: string }) {
  const { profile } = useStore();
  const [menu, setMenu] = useState<Menu | null>(null);
  const [error, setError] = useState("");
  const [showAll, setShowAll] = useState(false);
  useEffect(() => { api.menu(id).then(setMenu, (e) => setError(e.message)); }, [id, profile]);

  if (error) return <main className="page"><p className="error" role="alert">{error}</p></main>;
  if (!menu) return <main className="page" aria-busy="true" />;
  const r = menu.restaurant;
  const safe = menu.dishes.filter((d) => d.orderable);
  const rest = menu.dishes.filter((d) => !d.orderable);
  return (
    <>
      <Header title={r.name} back="#/browse" note={<>{r.cuisine}, {r.distance_km} km away, {r.is_open ? `open ${r.open_hours}` : "closed now"} <Rating value={r.rating} /></>} />
      <main className="page">
        {!r.is_open && <p className="notice">This restaurant is closed and isn't taking orders.</p>}
        {r.is_open && <StartGroup restaurantId={r.restaurant_id} />}
        {menu.notes.map((n) => <p key={n} className="notice small">{n}</p>)}
        {safe.map((d) => <DishRow key={d.dish_id} dish={d} />)}
        {rest.length > 0 && (
          <button className="link" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
            {showAll ? "Hide" : "Show"} {rest.length} {rest.length === 1 ? "dish" : "dishes"} you can't order
          </button>
        )}
        {showAll && rest.map((d) => <DishRow key={d.dish_id} dish={d} />)}
      </main>
      <CartBar docked />
    </>
  );
}

function StartGroup({ restaurantId }: { restaurantId: string }) {
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null); // a group order at another restaurant

  async function start() {
    try {
      location.hash = `#/group/${(await api.startGroup(restaurantId)).code}`;
    } catch (e) {
      setError((e as Error).message);
      setOpen((await api.myGroup().catch(() => null))?.code ?? null);
    }
  }

  return (
    <div className="stack" style={{ marginBottom: 8 }}>
      <button className="secondary" onClick={start}>Order together with friends</button>
      {error && <p className="error" role="alert">{error} {open && <a className="link" href={`#/group/${open}`}>Open it</a>}</p>}
    </div>
  );
}
