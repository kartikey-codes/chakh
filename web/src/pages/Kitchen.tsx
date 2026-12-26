import { useEffect, useState } from "react";
import { api } from "../api";
import type { Fact, Kitchen } from "../types";
import { Header, readable } from "../ui";

const SAYS: Record<string, string> = {
  means_allergen: "means",
  refers_to: "is another word for",
  often_has: "often has",
  usually_contains: "usually contains",
  is_a: "is a kind of",
  made_with: "is made with",
  eaten_at: "is eaten for",
};

function FactRow({ fact, decide, busy }: { fact: Fact; decide?: (id: number, approve: boolean) => void; busy?: boolean }) {
  return (
    <li className="item" style={{ flexWrap: "wrap" }}>
      <div className="grow" style={{ minWidth: 200 }}>
        <div><b>{fact.subject}</b> {SAYS[fact.predicate] ?? readable(fact.predicate)} <b>{readable(fact.object)}</b></div>
        <a className="small muted" style={{ textDecoration: "underline" }} href={fact.source} target="_blank" rel="noreferrer">{new URL(fact.source).hostname.replace(/^www\./, "")}</a>
        {decide && <div className="small muted">{fact.in_use ? "In use already, because it only adds caution" : "Not used until approved"}</div>}
      </div>
      {decide && (
        <div className="chips">
          <button className="chip" disabled={busy} onClick={() => decide(fact.id, false)} aria-label={`Reject: ${fact.subject} ${fact.object}`}>Reject</button>
          <button className="chip on" disabled={busy} onClick={() => decide(fact.id, true)} aria-label={`Approve: ${fact.subject} ${fact.object}`}>Approve</button>
        </div>
      )}
    </li>
  );
}

/** What Chakh has learned about food, and where from. The head taster decides on new facts here. */
export function KitchenPage() {
  const [kitchen, setKitchen] = useState<Kitchen | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { api.kitchen().then(setKitchen, (e) => setError(e.message)); }, []);

  async function decide(id: number, approve: boolean) {
    setBusy(true);
    setError("");
    try {
      setKitchen(await api.decideFact(id, approve));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const list = { listStyle: "none", margin: 0, padding: 0 };
  return (
    <>
      <Header title="What Chakh knows" note={kitchen ? `${kitchen.facts_in_use} food facts in use` : undefined} back="#/you" />
      <main className="page stack" style={{ gap: 28 }}>
        {error && <p className="error" role="alert">{error}</p>}
        <p>When someone asks for a food we don't know, a research agent reads about it and proposes a fact with its source. A warning counts at once. Anything else waits for a person.</p>
        {kitchen && (
          <>
            <section>
              <h2>Waiting for a person</h2>
              {kitchen.waiting.length ? (
                <ul style={list}>{kitchen.waiting.map((f) => <FactRow key={f.id} fact={f} busy={busy} decide={kitchen.can_review ? decide : undefined} />)}</ul>
              ) : <p className="muted" style={{ marginTop: 6 }}>Nothing is waiting.</p>}
            </section>
            {kitchen.sourced.length > 0 && (
              <section>
                <h2>Read and approved</h2>
                <ul style={list}>{kitchen.sourced.map((f) => <FactRow key={f.id} fact={f} />)}</ul>
              </section>
            )}
          </>
        )}
      </main>
    </>
  );
}
