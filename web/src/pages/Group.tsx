// Ordering together: friends open the link, say what they eat, and choose. No account needed.
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { Plate } from "../plates";
import { buzz, useStore } from "../store";
import type { Dish, Group, GroupLine, GroupPerson, Menu, Preview, Profile } from "../types";
import { dietLine, DishRow, FoodRules, Header, rupees, Stepper, Tick, Warning } from "../ui";
import { useSecondsLeft } from "./Order";
import { HEADLINES } from "./Orders";

const linkTo = (code: string) => `${location.origin}/#/group/${code}`;
const people = (n: number) => `${n} ${n === 1 ? "person" : "people"}`;

/** Opens the phone's share sheet, or copies where there is none. Resolves to true if it was copied. */
async function share(text: string, url?: string): Promise<boolean> {
  if (navigator.share) {
    await navigator.share({ text, url }).catch(() => {});
    return false;
  }
  await navigator.clipboard.writeText([text, url].filter(Boolean).join(" "));
  return true;
}

function ShareButton({ text, url, label, className = "primary" }: { text: string; url?: string; label: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button className={className} onClick={async () => { if (await share(text, url)) { setCopied(true); setTimeout(() => setCopied(false), 2500); } }}>
      <span role="status">{copied ? "Copied" : label}</span>
    </button>
  );
}

export function GroupPage({ code }: { code: string }) {
  const { profile } = useStore();
  const [group, setGroup] = useState<Group | null>(null);
  const [error, setError] = useState("");

  // Friends add dishes from their own phones, so look again every few seconds while this page is open.
  useEffect(() => {
    let current = true;
    const look = () => {
      if (document.hidden) return;
      api.group(code).then((g) => { if (current) { setGroup(g); setError(""); } }, (e) => { if (current) setError(e.message); });
    };
    look();
    const timer = setInterval(look, 3000);
    document.addEventListener("visibilitychange", look);
    return () => { current = false; clearInterval(timer); document.removeEventListener("visibilitychange", look); };
  }, [code, profile]);

  const back = profile ? "#/" : undefined;
  if (!group) return <><Header title="Order together" back={back} /><main className="page" aria-busy={!error}>{error && <p className="error" role="alert">{error}</p>}</main></>;
  return (
    <>
      <Header title="Order together" note={`From ${group.restaurant_name}`} back={back} />
      <main className="page stack" style={{ gap: 24, maxWidth: 640 }}>
        {error && <p className="error" role="alert">{error}</p>}
        {group.status === "placed" && group.me ? <Placed group={group} />
          : group.status !== "open" ? <Over group={group} />
          : group.me ? <Table group={group} setGroup={setGroup} />
          : <Join group={group} setGroup={setGroup} />}
      </main>
    </>
  );
}

function Over({ group }: { group: Group }) {
  const why = { placed: "This order has been placed", cancelled: "This group order was cancelled", expired: "This link has expired", open: "" }[group.status];
  return <div className="centre" style={{ paddingTop: 32 }}><Plate size={160} /><h2>{why}</h2><p className="muted">Ask {group.host_name} to start a new one.</p></div>;
}

// ---------- joining ----------

function Join({ group, setGroup }: { group: Group; setGroup: (g: Group) => void }) {
  const { profile } = useStore();
  const [draft, setDraft] = useState({ name: profile?.name ?? "", diet: profile?.diet ?? "", allergens: profile?.allergens ?? [] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function join(event: FormEvent) {
    event.preventDefault();
    // Never guess a diet: a wrong guess would show someone food they don't eat.
    if (!draft.diet) return setError("Choose what you eat first.");
    setBusy(true);
    setError("");
    try {
      setGroup(await api.joinGroup(group.code, draft));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="row">
        <Plate of={group.cuisine} size={92} />
        <div className="grow">
          <h1>{group.host_name} is ordering. What will you have?</h1>
          <p className="muted">{group.people === 1 ? "You're the first to join." : `${people(group.people)} so far.`}</p>
        </div>
      </div>
      <form className="stack" style={{ gap: 16 }} onSubmit={join}>
        <label>Your first name<input className="field" required maxLength={24} autoComplete="given-name" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
        <FoodRules value={draft} onChange={setDraft} />
        <p className="notice small">Only you can see what you avoid. The others, even {group.host_name}, just see the dishes you choose.</p>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>Join and choose</button>
      </form>
    </>
  );
}

// ---------- choosing together ----------

function Table({ group, setGroup }: { group: Group; setGroup: (g: Group) => void }) {
  const me = group.me!;
  const { profile } = useStore();
  const [menu, setMenu] = useState<Menu | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const rules = JSON.stringify([me.diet, me.allergens]);
  useEffect(() => { api.groupMenu(group.code).then(setMenu, (e) => setError(e.message)); }, [group.code, rules]);

  async function change(action: Promise<Group>) {
    setBusy(true);
    setError("");
    buzz();
    try {
      setGroup(await action);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  const mine = group.members.find((m) => m.id === me.id)!;
  const count = (d: Dish, shared: boolean) => (shared ? group.shared.filter((i) => i.mine) : mine.items).find((i) => i.dish_id === d.dish_id)?.quantity ?? 0;
  const set = (id: string, quantity: number, shared = false) => change(api.setGroupItem(group.code, id, quantity, shared));
  const safe = menu?.dishes.filter((d) => d.orderable) ?? [];
  const rest = menu?.dishes.filter((d) => !d.orderable) ?? [];

  return (
    <>
      {me.is_host && (
        <section className="stack">
          <h1>{group.people === 1 ? "Now invite your friends" : `${people(group.people)} at the table`}</h1>
          <p className="muted">Everyone adds their own dishes. Each one is checked against that person's diet and allergies, which stay private.</p>
          <ShareButton label="Share the link" text={`Order with me from ${group.restaurant_name}. Choose your dishes here:`} url={linkTo(group.code)} />
        </section>
      )}

      {me.not_for_you.length > 0 && (
        <section className="notice" role="status">
          <b>Not for you</b>
          {me.not_for_you.map((n) => <div key={n} className="row" style={{ gap: 8, marginTop: 6 }}><Tick ok={false} /><span>{n}</span></div>)}
          <div className="small" style={{ marginTop: 6 }}>Only you can see this.</div>
        </section>
      )}

      <section aria-label="Who is having what">
        {group.members.map((m) => (
          <Person key={m.id} person={m} me={m.id === me.id}>
            {me.is_host && !m.is_host && <button className="link small" disabled={busy} onClick={() => change(api.leaveGroup(group.code, m.id))} aria-label={`Remove ${m.name}`}>Remove</button>}
          </Person>
        ))}
        <Shared items={group.shared} count={group.people} remove={(i) => (i.mine || me.is_host) && set(i.dish_id, 0, true)} />
        <div className="total"><span className="big" style={{ fontSize: 20 }}>Total</span><span className="big">{rupees(group.total)}</span></div>
        {error && <p className="error" role="alert">{error}</p>}
      </section>

      {me.is_host ? <Seal group={group} /> : (
        <section className="stack">
          <button className={me.ready ? "secondary" : "primary"} disabled={busy} onClick={() => change(api.groupReady(group.code, !me.ready))}>
            {me.ready ? "I want to change something" : "I'm done choosing"}
          </button>
          <p className="small muted" style={{ textAlign: "center" }} role="status">{me.ready ? `${group.host_name} will place the order. This page will show when it's on its way.` : `Your share so far is ${rupees(mine.owes)}.`}</p>
        </section>
      )}

      <section>
        <div className="row"><h2 className="grow">Your menu</h2>{me.is_host ? <a className="link" href="#/you">Change</a> : <button className="link" aria-expanded={editing} onClick={() => setEditing(!editing)}>{editing ? "Close" : "Change"}</button>}</div>
        <p className="small muted">{dietLine(me.diet, me.allergens)}</p>
        {editing && <EditMe key={rules} group={group} save={async (draft) => { if (await change(api.updateGroupMe(group.code, draft))) setEditing(false); }} />}
        {menu?.notes.map((n) => <p key={n} className="notice small">{n}</p>)}
        {safe.map((d) => (
          <DishRow key={d.dish_id} dish={d} action={
            <div className="centre" style={{ gap: 0 }}>
              <Stepper name={d.name} quantity={count(d, false)} busy={busy} onChange={(n) => set(d.dish_id, n)} />
              {count(d, true) > 0
                ? <button className="link small" disabled={busy} onClick={() => set(d.dish_id, 0, true)}>Stop sharing</button>
                : <button className="link small" disabled={busy} onClick={() => set(d.dish_id, 1, true)} aria-label={`Share ${d.name} with everyone`}>Share it</button>}
            </div>
          } />
        ))}
        {rest.length > 0 && <button className="link" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>{showAll ? "Hide" : "Show"} {rest.length} {rest.length === 1 ? "dish" : "dishes"} you can't have</button>}
        {showAll && rest.map((d) => <DishRow key={d.dish_id} dish={d} action={null} />)}
      </section>

      {me.is_host
        ? <button className="link" disabled={busy} onClick={() => confirm("Cancel this group order for everyone?") && change(api.cancelGroup(group.code))}>Cancel this group order</button>
        : <button className="link" disabled={busy} onClick={() => change(api.leaveGroup(group.code, me.id))}>Leave this order</button>}
      {!profile && <p className="small muted" style={{ textAlign: "center" }}>Ordered with <a className="link" href="#/">Chakh</a></p>}
    </>
  );
}

function EditMe({ group, save }: { group: Group; save: (draft: Pick<Profile, "name" | "diet" | "allergens">) => void }) {
  const me = group.me!;
  const [draft, setDraft] = useState({ name: me.name, diet: me.diet, allergens: me.allergens });
  return (
    <form className="stack" style={{ gap: 16, padding: "12px 0" }} onSubmit={(e) => { e.preventDefault(); save(draft); }}>
      <FoodRules value={draft} onChange={setDraft} />
      <button className="secondary">Save</button>
    </form>
  );
}

function Person({ person, me, placed, children }: { person: GroupPerson; me: boolean; placed?: boolean; children?: React.ReactNode }) {
  return (
    <div className="item">
      {person.items[0] ? <Plate of={person.items[0].name} size={56} /> : <Plate size={56} />}
      <div className="grow">
        <div className="name">{me ? `${person.name} (you)` : person.name}</div>
        <div className="small muted">{person.items.length ? person.items.map((i) => `${i.quantity} × ${i.name}`).join(", ") : "Nothing yet"}</div>
        {person.items.map((i) => i.problem && <div key={i.dish_id} className="small error">{i.problem}</div>)}
        {person.items.map((i) => !i.problem && <Warning key={i.dish_id} text={i.warning} />)}
        {children}
      </div>
      <div style={{ textAlign: "right" }}>
        <b>{rupees(person.owes)}</b>
        {person.ready && !placed && <div className="small muted">Done</div>}
      </div>
    </div>
  );
}

function Shared({ items, count, remove }: { items: GroupLine[]; count: number; remove?: (i: GroupLine) => false | Promise<boolean> }) {
  const { profile } = useStore();
  if (!items.length) return null;
  return (
    <div className="item">
      <Plate of={items[0].name} size={56} />
      <div className="grow">
        <div className="name">For everyone</div>
        {items.map((i) => (
          <div key={i.added_by + i.dish_id} className="small muted">
            {i.quantity} × {i.name}, {rupees(i.line_total)} split between {count}
            {remove && (i.mine || (profile && i.problem)) && <> <button className="link small" onClick={() => remove(i)} aria-label={`Remove shared ${i.name}`}>Remove</button></>}
            {i.problem && <div className="error">{i.problem}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------- the host's preview and yes ----------

function Seal({ group }: { group: Group }) {
  const { profile, refreshCart } = useStore();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [again, setAgain] = useState<{ id: string; expires: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // The server refuses a seal once anything has changed. Dropping it here saves the host from finding out that way.
  const contents = JSON.stringify([group.members.map((m) => [m.id, m.items, m.owes]), group.shared, profile]);
  const drop = useCallback(() => { setPreview(null); setAgain(null); }, []);
  useEffect(drop, [contents, drop]);
  const seconds = useSecondsLeft(again?.expires ?? preview?.expires_at ?? null);

  async function attempt(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      drop();
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }
  const check = (approved?: number) => attempt(async () => { setAgain(null); setPreview(await api.previewGroup(group.code, approved)); });
  const place = (id: string) => attempt(async () => {
    const result = await api.place(id);
    if (!result.order) return setAgain({ id: result.confirmation_id!, expires: result.expires_at! });
    buzz(40);
    refreshCart();
    location.hash = `#/orders/${result.order.order_id}`;
  });

  const choosing = group.members.filter((m) => !m.ready && !m.is_host);
  const id = again?.id ?? preview?.confirmation_id;
  const sealed = id && seconds > 0;
  return (
    <section className="stack">
      {choosing.length > 0 && <p className="small muted" role="status">Still choosing: {choosing.map((m) => m.name).join(", ")}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {preview && (
        <dl className="facts" style={{ margin: 0 }}>
          <div><dt>To</dt><dd>{preview.delivery_address}</dd></div>
          <div><dt>Arrives in</dt><dd>about {preview.cart.eta_minutes} min</dd></div>
          {preview.cart.budget !== null && <div><dt>Your budget</dt><dd className={preview.cart.total > preview.cart.budget ? "error" : ""}>{rupees(preview.cart.budget)}</dd></div>}
        </dl>
      )}
      {sealed && (
        <div className="notice small">
          <b>Genie's taste test</b>
          <div className="row" style={{ gap: 8, marginTop: 6 }}><Tick /><span>Every dish was checked for the person eating it, and shared dishes for all {group.people}.</span></div>
          <div style={{ marginTop: 6 }}>Labels can be wrong and kitchens are shared. Ask the restaurant to pack and name each box separately.</div>
        </div>
      )}
      {again && sealed && <p className="notice" role="status">This is a big order. Please confirm {rupees(group.total)} once more.</p>}
      {sealed ? (
        <>
          <button className="primary" disabled={busy} onClick={() => place(id)}>{again ? `Yes, ${rupees(group.total)} is right` : "Yes, place order"}</button>
          <p className="small muted" style={{ textAlign: "center" }}>Sealed for {Math.floor(seconds / 60)} min {seconds % 60} s. If anyone changes a dish, the seal breaks.</p>
        </>
      ) : preview?.status === "needs_budget_approval" ? (
        <button className="primary" disabled={busy} onClick={() => check(preview.cart.total)}>Go over my budget this time</button>
      ) : (
        <button className="primary" disabled={busy || !group.total} onClick={() => check()}>Check this order</button>
      )}
    </section>
  );
}

// ---------- after ordering ----------

function Placed({ group }: { group: Group }) {
  const others = group.members.filter((m) => !m.is_host && m.owes);
  const split = [`${group.restaurant_name}, ${rupees(group.total)} in all.`, ...others.map((m) => `${m.name}: ${rupees(m.owes)}`)].join("\n");
  const mine = group.members.find((m) => m.id === group.me!.id)!;
  return (
    <>
      <div className="centre">
        <Plate of={mine.items[0]?.name ?? group.shared[0]?.name ?? group.cuisine} size={170} />
        <h1 role="status">{HEADLINES[group.order!.status]}</h1>
        <p className="muted">{group.me!.is_host ? "You paid for everyone." : `${group.host_name} placed the order. Your share is ${rupees(mine.owes)}.`}</p>
      </div>
      {group.me!.not_for_you.length > 0 && <div className="notice"><b>Not for you</b>{group.me!.not_for_you.map((n) => <div key={n}>{n}</div>)}</div>}
      <section>
        <h2>Who had what</h2>
        {group.members.map((m) => <Person key={m.id} person={m} me={m.id === group.me!.id} placed />)}
        <Shared items={group.shared} count={group.people} />
        <div className="total"><span className="big" style={{ fontSize: 20 }}>Total</span><span className="big">{rupees(group.total)}</span></div>
      </section>
      {group.me!.is_host && (
        <div className="stack">
          {others.length > 0 && <ShareButton label="Share the split" text={split} />}
          <a className="secondary" href={`#/orders/${group.order_id}`}>Track this order</a>
        </div>
      )}
    </>
  );
}
