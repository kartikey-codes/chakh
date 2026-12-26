import { useEffect, useState } from "react";
import { api } from "../api";
import { cuisines, Plate } from "../plates";
import { useStore } from "../store";
import type { Group, Match, Suggestions } from "../types";
import { Composer, DishRow, Icon, Rating, readable, rupees, VegMark } from "../ui";
import { CartBar } from "./Order";

export function RestaurantRow({ r, plate }: { r: Match; plate?: string }) {
  return (
    <a className="item" href={`#/menu/${r.restaurant_id}`}>
      <Plate of={plate ?? r.top_dishes[0]?.name ?? r.cuisine} size={60} />
      <div className="grow">
        <div className="name">{r.name}</div>
        <div className="small muted">{r.cuisine}</div>
      </div>
      <div style={{ textAlign: "right", fontSize: 15 }}>
        <b>{r.eta_minutes} min</b>
        <div><Rating value={r.rating} /></div>
      </div>
    </a>
  );
}

export function Home() {
  const { profile, say, messages, thinking } = useStore();
  const [quick, setQuick] = useState<Match[]>([]);
  const [group, setGroup] = useState<Group | null>(null);
  const [ideas, setIdeas] = useState<Suggestions | null>(null);

  useEffect(() => {
    api.search({ sort_by: "eta", limit: 3 }).then((r) => setQuick(r.restaurants), () => {});
    api.suggestions().then(setIdeas, () => {});
    api.myGroup().then(setGroup, () => {});
  }, [profile]);

  function ask(text: string, spoken = false) {
    say(text, spoken);
    location.hash = "#/chat";
  }

  const avoid = profile!.allergens.map((a) => `No ${readable(a)}`);
  return (
    <>
      <header className="top phone-only">
        <span style={{ color: "var(--theme)" }}><Icon name="pin" /></span>
        <a className="grow" href="#/you">
          <b style={{ fontSize: 17 }}>{profile!.city}</b>
          <div className="small muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{profile!.address}</div>
        </a>
        <a className="diet" href="#/you">
          {profile!.diet !== "nonveg" && <VegMark type={profile!.diet === "eggetarian" ? "egg" : "veg"} />}
          {avoid.length > 1 ? `${avoid[0]} +${avoid.length - 1}` : (avoid[0] ?? "Your diet")}
        </a>
      </header>
      <main className="page stack" style={{ gap: 26 }}>
        {group && (
          <a className="notice row" href={`#/group/${group.code}`}>
            <span className="grow"><b>Your group order is open</b><br /><span className="small">{group.restaurant_name}, {group.people} {group.people === 1 ? "person" : "people"}, {rupees(group.total)}</span></span>
            <b>Open</b>
          </a>
        )}
        <div className="stack">
          <h1>What do you feel like eating?</h1>
          <Composer hero onSend={ask} disabled={thinking} placeholder="Spicy, under ₹300, in 30 min…" />
          <div className="chips">
            {messages.length > 0 && <a className="chip on row" href="#/chat">Back to our chat</a>}
            {["Kuch spicy khilao", "Light dinner", "Dessert under ₹150"].map((t) => <button key={t} className="chip" disabled={thinking} onClick={() => ask(t)}>{t}</button>)}
          </div>
        </div>
        <nav className="cuisines" aria-label="Cuisines">
          {cuisines.map((c) => <a key={c} href={`#/browse/${c}`}><Plate of={c} size={72} />{c}</a>)}
        </nav>
        {ideas && ideas.dishes.length > 0 && (
          <section>
            <h2>{ideas.based_on === "from past orders" ? "Based on your orders" : `Good for ${ideas.based_on.replace("popular for ", "")}`}</h2>
            {ideas.dishes.map((d) => <DishRow key={d.dish_id} dish={d} from={d.restaurant_name} />)}
          </section>
        )}
        {quick.length > 0 && (
          <section>
            <h2>Quickest to you</h2>
            {quick.map((r) => <RestaurantRow key={r.restaurant_id} r={r} plate={r.cuisine} />)}
          </section>
        )}
      </main>
      <CartBar docked />
    </>
  );
}
