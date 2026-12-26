import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Plate } from "../plates";
import { useStore } from "../store";
import type { Profile } from "../types";
import { ProfileFields } from "./You";

const NEW: Profile = { name: "", diet: "veg", allergens: [], city: "Bengaluru", budget: 500, address: "" };

export function Login() {
  const { setProfile } = useStore();
  const [joining, setJoining] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [draft, setDraft] = useState(NEW);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setProfile(joining ? await api.signup(email, password, draft) : await api.login(email, password));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="page" style={{ maxWidth: 480 }}>
      <div className="row" style={{ margin: "12px 0 20px" }}>
        <Plate of="dosa" size={76} />
        <div>
          <div className="small" style={{ color: "var(--theme)", fontWeight: 700 }}>Chakh</div>
          <h1>{joining ? "Tell Genie about you" : "Hungry? Just say so."}</h1>
          <p className="muted">{joining ? "Genie never adds a dish that breaks these." : "Genie tastes, lists and seals every order, like the royal kitchens did."}</p>
        </div>
      </div>
      <form className="stack" style={{ gap: 16 }} onSubmit={submit}>
        <label>Email<input className="field" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>
          Password
          <input className="field" type="password" required minLength={8} autoComplete={joining ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
          {joining && <small>At least 8 characters</small>}
        </label>
        {joining && <ProfileFields value={draft} onChange={setDraft} />}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{joining ? "Create account" : "Log in"}</button>
        <button type="button" className="link" onClick={() => { setJoining(!joining); setError(""); }}>
          {joining ? "I already have an account" : "New here? Create an account"}
        </button>
      </form>
    </main>
  );
}
