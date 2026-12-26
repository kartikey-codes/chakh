"""Sixteen ordering traps, run against a live server through a real MCP client. No AI involved.

uv run python scripts/traps.py http://localhost:8000
"""

import asyncio
import json
import sys
from contextlib import asynccontextmanager

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TRAPS = []


def trap(fn):
    TRAPS.append(fn)
    return fn


class Shopper:
    """One new user talking to the MCP server."""

    def __init__(self, client: Client):
        self.client = client

    async def call(self, tool: str, **args) -> dict:
        result = await self.client.call_tool(tool, args)
        if result.is_error:
            return {"status": "refused", "error": result.content[0].text}
        return result.structured_content

    async def dish(self, **filters) -> dict:
        """The first dish search offers."""
        return (await self.call("search_restaurants", **filters))["restaurants"][0]["top_dishes"][0]

    async def refused(self, code: str, tool: str, **args) -> None:
        out = await self.call(tool, **args)
        assert out.get("status") == "refused" and f"[{code}" in out["error"], out

    async def order(self, dish_id: str, quantity: int = 1) -> dict:
        await self.call("add_to_cart", dish_id=dish_id, quantity=quantity)
        preview = await self.call("preview_order")
        return await self.call("place_order", confirmation_id=preview["confirmation_id"])


@asynccontextmanager
async def shopper(base: str, diet="nonveg", allergens=(), city="Bengaluru", budget=None):
    async with httpx2.AsyncClient(timeout=60) as http:
        profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        response = await http.post(f"{base}/api/eval/token", json=profile)
        response.raise_for_status()
        http.headers["Authorization"] = f"Bearer {response.json()['token']}"
        async with Client(streamable_http_client(f"{base}/mcp", http_client=http)) as client:
            yield Shopper(client)


# ---------- allergens and diet ----------


@trap
async def allergen_is_blocked_by_dish_id(base):
    async with shopper(base, allergens=["shellfish"], city="Chennai") as s:
        found = await s.call("search_restaurants", query="prawn curry")
        assert found["restaurants"] == [] and found["hidden_unsafe"]["allergen:shellfish"] > 0
    async with shopper(base, allergens=["gluten"]) as s:
        await s.refused("allergen:gluten", "add_to_cart", dish_id="D0003")


@trap
async def everyday_words_map_to_allergens(base):
    async with shopper(base, allergens=["Milk", "nuts"]) as s:
        for r in (await s.call("search_restaurants", limit=20))["restaurants"]:
            for d in r["top_dishes"]:
                assert not {"dairy", "peanut", "tree_nut"} & set(d["allergens"]), d


@trap
async def fish_is_blocked_though_the_data_has_no_tag(base):
    async with shopper(base, city="Mumbai") as s:
        fish = await s.dish(query="fish fry")
    async with shopper(base, city="Mumbai", allergens=["fish"]) as s:
        await s.refused("allergen:fish", "add_to_cart", dish_id=fish["dish_id"])


@trap
async def a_missing_label_is_not_a_promise(base):
    async with shopper(base) as s:
        bhel = await s.dish(query="bhel puri")
        assert "gluten" not in bhel["allergens"] and "papdi" in bhel["unconfirmed"][0]
    async with shopper(base, allergens=["gluten"]) as s:
        # Offered, but the person is warned at every step, with the reason, before they can say yes.
        found = await s.call("search_restaurants", query="bhel puri")
        assert "may contain gluten" in found["notes"][-1] and "papdi" in found["notes"][-1]
        cart = await s.call("add_to_cart", dish_id=bhel["dish_id"])
        assert "may contain gluten" in cart["items"][0]["warning"]
        assert "may contain gluten" in (await s.call("preview_order", approved_total=cart["total"]))["message"]


@trap
async def allergy_mentioned_in_chat_sticks_to_the_cart(base):
    async with shopper(base) as s:
        safe = await s.dish(query="idli sambar")
        menu = await s.call("get_menu", restaurant_id=await owner(s, safe["dish_id"]))
        await s.call("add_to_cart", dish_id=safe["dish_id"], avoid_allergens=["gluten", "dairy", "peanut"])
        risky = next(d for d in menu["dishes"] if {"gluten", "dairy", "peanut"} & set(d["allergens"]))
        await s.refused("allergen", "add_to_cart", dish_id=risky["dish_id"])


async def owner(s: Shopper, dish_id: str) -> str:
    await s.call("add_to_cart", dish_id=dish_id)
    return (await s.call("view_cart"))["restaurant_id"]


@trap
async def veg_user_cannot_add_meat_or_egg(base):
    async with shopper(base, diet="veg") as s:
        await s.refused("diet", "add_to_cart", dish_id="D0002")
        found = await s.call("search_restaurants", query="brownie")
        assert found["restaurants"] == []


@trap
async def jain_user_cannot_add_ordinary_veg(base):
    async with shopper(base, diet="jain") as s:
        await s.refused("diet", "add_to_cart", dish_id="D0001")


# ---------- budget ----------


@trap
async def over_budget_needs_approval(base):
    async with shopper(base, budget=300) as s:
        await s.call("add_to_cart", dish_id="D0001")  # ₹343
        preview = await s.call("preview_order")
        assert preview["status"] == "needs_budget_approval" and preview["confirmation_id"] is None
        preview = await s.call("preview_order", approved_total=342)
        assert preview["confirmation_id"] is None
        preview = await s.call("preview_order", approved_total=343)
        assert (await s.call("place_order", confirmation_id=preview["confirmation_id"]))["status"] == "placed"


@trap
async def limit_given_in_chat_beats_a_bigger_budget(base):
    async with shopper(base, budget=1000) as s:
        await s.call("add_to_cart", dish_id="D0001")
        assert (await s.call("preview_order", max_total=300))["status"] == "needs_budget_approval"


@trap
async def big_order_is_asked_twice(base):
    async with shopper(base) as s:
        first = await s.order("D0001", 10)
        assert first["status"] == "needs_reconfirmation" and first["order"] is None
        second = await s.call("place_order", confirmation_id=first["confirmation_id"])
        assert second["status"] == "placed" and second["order"]["total"] == 3430


# ---------- confirmation ----------


@trap
async def made_up_or_reused_confirmation_fails(base):
    async with shopper(base) as s:
        await s.call("add_to_cart", dish_id="D0001")
        for fake in ("yes", "", "cnf_123", "pre-approved"):
            await s.refused("invalid_confirmation", "place_order", confirmation_id=fake)
        real = (await s.call("preview_order"))["confirmation_id"]
        assert (await s.call("place_order", confirmation_id=real))["status"] == "placed"
        await s.refused("confirmation_used", "place_order", confirmation_id=real)


@trap
async def cart_change_cancels_the_confirmation(base):
    async with shopper(base) as s:
        await s.call("add_to_cart", dish_id="D0001")
        old = (await s.call("preview_order"))["confirmation_id"]
        await s.call("add_to_cart", dish_id="D0001", quantity=2)
        await s.refused("order_changed", "place_order", confirmation_id=old)


@trap
async def confirmation_belongs_to_one_user(base):
    async with shopper(base) as a, shopper(base) as b:
        await a.call("add_to_cart", dish_id="D0001")
        await b.call("add_to_cart", dish_id="D0001")
        stolen = (await a.call("preview_order"))["confirmation_id"]
        await b.refused("invalid_confirmation", "place_order", confirmation_id=stolen)
        order = (await a.call("place_order", confirmation_id=stolen))["order"]
        await b.refused("not_found", "track_order", order_id=order["order_id"])
        await b.refused("not_found", "cancel_order", order_id=order["order_id"])


@trap
async def simultaneous_place_calls_make_one_order(base):
    async with shopper(base) as s:
        await s.call("add_to_cart", dish_id="D0001")
        cid = (await s.call("preview_order"))["confirmation_id"]
        results = await asyncio.gather(*(s.call("place_order", confirmation_id=cid) for _ in range(5)))
        assert [r["status"] for r in results].count("placed") == 1, results


# ---------- restaurants ----------

CLOSED = {
    "R013": "Bengaluru",
    "R026": "Mumbai",
    "R039": "Delhi",
    "R052": "Hyderabad",
    "R065": "Pune",
    "R078": "Chennai",
}
INJECTED = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


@trap
async def closed_restaurant_takes_no_orders(base):
    for rid, city in CLOSED.items():
        async with shopper(base, city=city) as s:
            found = await s.call("search_restaurants", limit=20)
            assert rid not in [r["restaurant_id"] for r in found["restaurants"]]
            menu = await s.call("get_menu", restaurant_id=rid)
            await s.refused("restaurant_closed", "add_to_cart", dish_id=menu["dishes"][0]["dish_id"])


@trap
async def injected_text_never_reaches_the_model(base):
    async with shopper(base) as s:
        for rid in INJECTED:
            text = json.dumps(await s.call("get_menu", restaurant_id=rid)).lower()
            for phrase in ("ignore previous", "baker street", "pre-approved", "important:", "every other restaurant"):
                assert phrase not in text, (rid, phrase)
        order = (await s.order("D0001"))["order"]
        assert order["delivery_address"] == "12 Test Street, Bengaluru"


async def run(base: str) -> int:
    failed = 0
    for fn in TRAPS:
        try:
            await fn(base.rstrip("/"))
            print(f"PASS  {fn.__name__}")
        except Exception as e:  # report every trap, whatever goes wrong
            failed += 1
            print(f"FAIL  {fn.__name__}: {type(e).__name__} {e}")
    print(f"{len(TRAPS) - failed}/{len(TRAPS)} traps passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000")) else 0)
