import { useEffect, useState } from "react";
import { Browse } from "./pages/Browse";
import { ChatPage } from "./pages/Chat";
import { GroupPage } from "./pages/Group";
import { Home } from "./pages/Home";
import { KitchenPage } from "./pages/Kitchen";
import { Login } from "./pages/Login";
import { MenuPage } from "./pages/Menu";
import { OrderPage, OrderPanel } from "./pages/Order";
import { Orders, Track } from "./pages/Orders";
import { You } from "./pages/You";
import { Plate } from "./plates";
import { useStore } from "./store";
import { Icon } from "./ui";

/** The address after #, split up: "#/orders/ORD-1" -> ["orders", "ORD-1"]. */
function useRoute(): string[] {
  const read = () => decodeURIComponent(location.hash.replace(/^#\//, "")).split("/");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => {
      setRoute(read());
      scrollTo(0, 0);
    };
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function App() {
  const { profile } = useStore();
  const [page, id] = useRoute();
  // A friend with a group link doesn't need an account.
  if (!profile && page === "group" && id) return <div className="app"><div className="main grow alone"><div><GroupPage key={id} code={id} /></div></div></div>;
  if (!profile) return <Login />;

  const screens: Record<string, [string, React.ReactNode]> = {
    "": ["genie", <Home />],
    chat: ["genie", <ChatPage />],
    browse: ["browse", <Browse key={id} cuisine={id} />],
    menu: ["browse", <MenuPage key={id} id={id} />],
    order: ["genie", <OrderPage />],
    orders: ["orders", id ? <Track key={id} id={id} /> : <Orders />],
    group: ["orders", id ? <GroupPage key={id} code={id} /> : <Orders />],
    you: ["you", <You />],
    kitchen: ["you", <KitchenPage />],
  };
  const [tab, screen] = screens[page] ?? screens[""];
  const hasTabs = !["chat", "order"].includes(page); // these keep the bottom of a phone screen for their own actions

  const tabs = (className: string) => (
    <nav className={`tabs ${className}`} aria-label="Main">
      {([["genie", "#/", "chat", "Genie"], ["browse", "#/browse", "search", "Browse"], ["orders", "#/orders", "orders", "Orders"], ["you", "#/you", "you", "You"]] as const).map(
        ([key, href, icon, label]) => (
          <a key={key} href={href} aria-current={key === tab ? "page" : undefined}>
            <Icon name={icon} />
            {label}
          </a>
        ),
      )}
    </nav>
  );

  return (
    <div className="app">
      <div className="shell-top wide-only">
        <a className="brand big grow" href="#/"><Plate of="dosa" size={42} />Chakh</a>
        {tabs("wide-only")}
      </div>
      <div className={`main grow ${page === "group" ? "alone" : ""}`}>
        <div>{screen}</div>
        {page !== "group" && <aside className="side" aria-label="Your order">{page !== "order" && <OrderPanel />}</aside>}
      </div>
      {hasTabs && tabs("phone-only")}
    </div>
  );
}
