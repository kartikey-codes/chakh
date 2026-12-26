import { useEffect, useState } from "react";
import { api } from "../api";
import { cuisines } from "../plates";
import type { SearchResult } from "../types";
import { readable } from "../ui";
import { RestaurantRow } from "./Home";
import { CartBar } from "./Order";

export function Browse({ cuisine }: { cuisine?: string }) {
  const [text, setText] = useState("");
  const [cheap, setCheap] = useState(false);
  const [fast, setFast] = useState(false);
  const [found, setFound] = useState<SearchResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true; // ignore answers to an older search
    const timer = setTimeout(() => {
      api.search({ q: text, cuisine, max_price: cheap ? 200 : undefined, max_eta_minutes: fast ? 30 : undefined }).then(
        (r) => { if (current) { setFound(r); setError(""); } },
        (e) => current && setError(e.message),
      );
    }, text ? 250 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [text, cuisine, cheap, fast]);

  const hidden = Object.entries(found?.hidden_unsafe ?? {});
  return (
    <>
      <main className="page stack">
        <h1>Browse</h1>
        <input className="field" type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Dish or restaurant" aria-label="Search dishes and restaurants" />
        <div className="chips">
          <button className={`chip ${cheap ? "on" : ""}`} aria-pressed={cheap} onClick={() => setCheap(!cheap)}>Under ₹200</button>
          <button className={`chip ${fast ? "on" : ""}`} aria-pressed={fast} onClick={() => setFast(!fast)}>Within 30 min</button>
          <select className="chip" aria-label="Cuisine" value={cuisine ?? ""} onChange={(e) => (location.hash = `#/browse/${e.target.value}`)}>
            <option value="">All cuisines</option>
            {cuisines.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {hidden.length > 0 && (
          <p className="notice small">
            Left out for you: {hidden.map(([why, n]) => `${n} ${n === 1 ? "dish" : "dishes"} ${why === "diet" ? "outside your diet" : `with ${readable(why.replace("allergen:", ""))}`}`).join(", ")}.
          </p>
        )}
        {found && found.restaurants.length === 0 && <p>{hidden.length ? "Nothing that matches is safe for you." : "Nothing matches. Try fewer filters."}</p>}
        <div>{found?.restaurants.map((r) => <RestaurantRow key={r.restaurant_id} r={r} />)}</div>
      </main>
      <CartBar docked />
    </>
  );
}
