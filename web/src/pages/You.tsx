import { useState, type FormEvent } from "react";
import { api } from "../api";
import { useStore } from "../store";
import type { Profile } from "../types";
import { FoodRules } from "../ui";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];

/** Used when signing up and when editing. */
export function ProfileFields({ value, onChange }: { value: Profile; onChange: (p: Profile) => void }) {
  const set = (change: Partial<Profile>) => onChange({ ...value, ...change });
  const [where, setWhere] = useState("");

  function locate() {
    setWhere("Finding you…");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        set({ lat: coords.latitude, lng: coords.longitude });
        setWhere("Got it. Delivery times will use this spot.");
      },
      () => setWhere("Couldn't get your location. Delivery times will use the city centre."),
    );
  }

  return (
    <>
      <label>Name<input className="field" maxLength={80} autoComplete="given-name" value={value.name} onChange={(e) => set({ name: e.target.value })} /></label>
      <FoodRules value={value} onChange={onChange} />
      <label>
        City
        <select className="field" value={value.city} onChange={(e) => { set({ city: e.target.value, lat: null, lng: null }); setWhere(""); }}>
          {CITIES.map((c) => <option key={c}>{c}</option>)}
        </select>
      </label>
      <label>Address<input className="field" required minLength={3} maxLength={300} autoComplete="street-address" value={value.address} onChange={(e) => set({ address: e.target.value })} /></label>
      <div>
        <button type="button" className="link" onClick={locate}>Use my current location</button>
        {where && <div className="small muted" role="status">{where}</div>}
      </div>
      <label>
        Usual budget for one order, in ₹
        <input className="field" type="number" min={1} inputMode="numeric" value={value.budget ?? ""} onChange={(e) => set({ budget: e.target.value ? Number(e.target.value) : null })} />
        <small>Genie asks before going over. Leave empty for no limit.</small>
      </label>
    </>
  );
}

export function You() {
  const { profile, setProfile, refreshCart } = useStore();
  const [draft, setDraft] = useState(profile!);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [token, setToken] = useState("");

  async function save(event: FormEvent) {
    event.preventDefault();
    try {
      const saved = await api.saveProfile(draft);
      setProfile(saved);
      setDraft(saved);
      setNote({ ok: true, text: "Saved" });
      refreshCart();
    } catch (e) {
      setNote({ ok: false, text: (e as Error).message });
    }
  }

  return (
    <main className="page stack" style={{ gap: 28, maxWidth: 560 }}>
      <h1>You</h1>
      <form className="stack" style={{ gap: 16 }} onSubmit={save}>
        <ProfileFields value={draft} onChange={(p) => { setDraft(p); setNote(null); }} />
        {note && <p role="status" className={note.ok ? "muted" : "error"}>{note.text}</p>}
        <button className="primary">Save</button>
      </form>
      <section className="stack">
        <h2>Order from Claude or Cursor</h2>
        <p className="muted">Connect Chakh to another assistant with this address and a private token. Your diet and allergies still apply there.</p>
        <div className="token">{location.origin + "/mcp"}</div>
        {token ? (
          <>
            <div className="token">{token}</div>
            <p className="small muted">Copy it now, it won't be shown again. Anyone who has it can order as you.</p>
          </>
        ) : (
          <button className="secondary" onClick={() => api.mcpToken().then((t) => setToken(t.token), (e) => setNote({ ok: false, text: e.message }))}>Create a token</button>
        )}
      </section>
      <section className="stack">
        <h2>How Genie knows its food</h2>
        <p className="muted">See the facts behind a warning, and where each one was read.</p>
        <a className="secondary" href="#/kitchen">What Chakh knows</a>
      </section>
      <button className="link" onClick={() => api.logout().finally(() => { setProfile(null); location.hash = "#/"; })}>Log out</button>
    </main>
  );
}
