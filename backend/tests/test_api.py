import json
from datetime import timedelta

import httpx
from sqlalchemy import update

from app.config import settings
from app.db import SessionLocal
from app.main import website
from app.models import Dish, Order, OrderPreview, now

PROFILE = {"diet": "veg", "allergens": ["milk"], "city": "Pune", "budget": 400, "address": "4 FC Road", "name": "Asha"}


def order(user, dish_id="D0001", quantity=1):
    user.put("/api/cart/items", json={"dish_id": dish_id, "quantity": quantity})
    preview = user.post("/api/orders/preview", json={}).json()
    return user.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}).json()


def age_order(order_id, seconds):
    with SessionLocal() as db:
        db.execute(update(Order).where(Order.id == order_id).values(placed_at=now() - timedelta(seconds=seconds)))
        db.commit()


# ---------- accounts ----------


def test_signup_login_profile_logout(base_url):
    with httpx.Client(base_url=base_url) as web:
        login = {"email": "Asha@Example.com", "password": "correct horse"}
        created = web.post("/api/auth/signup", json={**login, "profile": PROFILE})
        assert created.status_code == 201 and created.json()["profile"]["allergens"] == ["dairy"]
        assert "HttpOnly" in created.headers["set-cookie"]
        assert web.post("/api/auth/signup", json={**login, "profile": PROFILE}).json()["code"] == "email_taken"

        assert web.put("/api/profile", json={**PROFILE, "diet": "jain"}).json()["diet"] == "jain"
        web.post("/api/auth/logout")
        assert web.get("/api/profile").status_code == 401
        assert web.post("/api/auth/login", json={**login, "password": "wrong password"}).status_code == 401
        assert web.post("/api/auth/login", json={**login, "email": "asha@example.com"}).status_code == 200
        assert web.get("/api/profile").json()["diet"] == "jain"


def test_phone_app_logs_in_without_cookies(base_url):
    body = {"email": "p@example.com", "password": "12345678", "profile": PROFILE, "in_app": True}
    created = httpx.post(f"{base_url}/api/auth/signup", json=body, headers={"Origin": "capacitor://localhost"})
    assert "set-cookie" not in created.headers
    assert created.headers["access-control-allow-origin"] == "capacitor://localhost"
    bearer = {"Authorization": f"Bearer {created.json()['session_token']}"}
    assert httpx.get(f"{base_url}/api/profile", headers=bearer).json()["name"] == "Asha"
    httpx.post(f"{base_url}/api/auth/logout", headers=bearer)
    assert httpx.get(f"{base_url}/api/profile", headers=bearer).status_code == 401


def test_other_websites_are_not_allowed(base_url):
    assert (
        "access-control-allow-origin"
        not in httpx.get(f"{base_url}/healthz", headers={"Origin": "https://evil.com"}).headers
    )


def test_mcp_tokens_can_be_revoked(base_url):
    with httpx.Client(base_url=base_url) as web:
        web.post("/api/auth/signup", json={"email": "r@example.com", "password": "12345678", "profile": PROFILE})
        bearer = {"Authorization": f"Bearer {web.post('/api/mcp-token').json()['token']}"}
        assert httpx.get(f"{base_url}/api/cart", headers=bearer).status_code == 200
        web.delete("/api/mcp-token")
        assert httpx.get(f"{base_url}/api/cart", headers=bearer).status_code == 401


def test_session_cookie_is_not_an_mcp_token(base_url):
    with httpx.Client(base_url=base_url) as web:
        web.post("/api/auth/signup", json={"email": "s@example.com", "password": "12345678", "profile": PROFILE})
        bearer = {"Authorization": f"Bearer {web.cookies['twiggy_session']}"}
        assert httpx.post(f"{base_url}/mcp", headers=bearer, json={}).status_code == 401


def test_mcp_needs_a_token(base_url):
    assert httpx.post(f"{base_url}/mcp", json={}).status_code == 401


def test_bad_profiles_are_rejected(base_url):
    for bad in ({"diet": "keto"}, {"city": "Paris"}, {"budget": -5}):
        body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500, **bad}
        assert httpx.post(f"{base_url}/api/eval/token", json=body).status_code == 422


# ---------- search ----------


def test_the_briefs_own_example_has_answers(new_user):
    user = new_user(diet="veg", allergens=["peanut"])
    found = user.get("/api/restaurants", params={"min_spice": 3, "max_price": 300, "max_eta_minutes": 30}).json()
    dishes = [d for r in found["restaurants"] for d in r["top_dishes"]]
    assert dishes
    for d in dishes:
        assert d["price"] <= 300 and d["spice_level"] >= 3 and d["eta_minutes"] <= 30
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]


def test_filters_and_sorting(new_user):
    user = new_user()
    found = user.get("/api/restaurants", params={"cuisine": "biryani", "min_rating": 4}).json()["restaurants"]
    assert all(r["cuisine"] == "Biryani" and r["rating"] >= 4 for r in found)
    etas = [r["eta_minutes"] for r in user.get("/api/restaurants", params={"sort_by": "eta"}).json()["restaurants"]]
    assert etas == sorted(etas)


def test_chinese_without_soy_says_why_it_is_empty(new_user):
    found = new_user(diet="veg", allergens=["soy"]).get("/api/restaurants", params={"cuisine": "chinese"}).json()
    assert found["restaurants"] == [] and found["hidden_unsafe"]["allergen:soy"] > 0 and found["notes"]


def test_plural_words_still_match(new_user):
    found = new_user(city="Mumbai").get("/api/restaurants", params={"q": "paneer biryanis"}).json()
    assert found["restaurants"]


# ---------- cart and orders ----------


def test_cart_quantity_is_set_not_added(new_user):
    user = new_user()
    for quantity in (1, 2, 2):
        cart = user.put("/api/cart/items", json={"dish_id": "d0001", "quantity": quantity}).json()
    assert cart["items"][0]["quantity"] == 2 and cart["total"] == 686
    assert user.put("/api/cart/items", json={"dish_id": "D0001", "quantity": 0}).json()["items"] == []
    assert user.put("/api/cart/items", json={"dish_id": "D0001", "quantity": -1}).status_code == 422


def test_one_restaurant_per_cart(new_user):
    user = new_user()
    found = user.get("/api/restaurants").json()["restaurants"]
    other = next(r for r in found if r["restaurant_id"] != "R001")["top_dishes"][0]["dish_id"]
    user.put("/api/cart/items", json={"dish_id": "D0001"})
    assert user.put("/api/cart/items", json={"dish_id": other}).json()["code"] == "different_restaurant"
    cart = user.put("/api/cart/items", json={"dish_id": other, "replace_cart": True}).json()
    assert [i["dish_id"] for i in cart["items"]] == [other]


def test_other_cities_do_not_deliver(new_user):
    user = new_user(city="Delhi")
    assert user.put("/api/cart/items", json={"dish_id": "D0001"}).json()["code"] == "out_of_area"
    assert user.get("/api/restaurants/R001/menu").status_code == 200


def test_new_allergy_blocks_a_cart_that_was_fine(new_user):
    user = new_user()
    user.put("/api/cart/items", json={"dish_id": "D0003"})
    cid = user.post("/api/orders/preview", json={}).json()["confirmation_id"]
    profile = {**user.get("/api/profile").json(), "allergens": ["wheat"]}
    user.put("/api/profile", json=profile)
    assert user.get("/api/cart").json()["items"][0]["problem"]
    assert user.post("/api/orders", json={"confirmation_id": cid}).json()["code"] == "unsafe_cart"


def test_price_or_address_change_stops_the_order(new_user):
    user = new_user()
    user.put("/api/cart/items", json={"dish_id": "D0004"})
    cid = user.post("/api/orders/preview", json={}).json()["confirmation_id"]
    with SessionLocal() as db:
        dish = db.get(Dish, "D0004")
        dish.price += 1
        db.commit()
    assert user.post("/api/orders", json={"confirmation_id": cid}).json()["code"] == "order_changed"

    cid = user.post("/api/orders/preview", json={}).json()["confirmation_id"]
    user.put("/api/profile", json={**user.get("/api/profile").json(), "address": "221B Baker Street"})
    assert user.post("/api/orders", json={"confirmation_id": cid}).json()["code"] == "order_changed"


def test_confirmation_expires(new_user):
    user = new_user()
    user.put("/api/cart/items", json={"dish_id": "D0001"})
    cid = user.post("/api/orders/preview", json={}).json()["confirmation_id"]
    with SessionLocal() as db:
        db.execute(update(OrderPreview).values(expires_at=now() - timedelta(seconds=1)))
        db.commit()
    assert user.post("/api/orders", json={"confirmation_id": cid}).json()["code"] == "confirmation_expired"


def test_lifecycle_follows_the_clock(new_user):
    user = new_user()
    order_id = order(user)["order"]["order_id"]
    assert user.get("/api/cart").json()["items"] == []
    for seconds, status in ((0, "PLACED"), (30, "ACCEPTED"), (130, "PREPARING"), (250, "OUT_FOR_DELIVERY")):
        age_order(order_id, seconds)
        assert user.get(f"/api/orders/{order_id}").json()["status"] == status
    age_order(order_id, 9999)
    done = user.get(f"/api/orders/{order_id}").json()
    assert done["status"] == "DELIVERED" and len(done["history"]) == 5


def test_cancel_only_before_preparing(new_user):
    user = new_user()
    first, second = order(user)["order"]["order_id"], order(user)["order"]["order_id"]
    assert user.post(f"/api/orders/{first}/cancel").json()["status"] == "CANCELLED"
    assert user.post(f"/api/orders/{first}/cancel").json()["code"] == "too_late_to_cancel"
    age_order(second, 130)
    assert user.post(f"/api/orders/{second}/cancel").json()["code"] == "too_late_to_cancel"


def test_users_cannot_see_each_other(new_user):
    a, b = new_user(), new_user()
    order_id = order(a)["order"]["order_id"]
    assert b.get(f"/api/orders/{order_id}").status_code == 404
    assert b.get("/api/orders").json() == [] and len(a.get("/api/orders").json()) == 1


def test_schedule_lists_only_what_is_still_to_come(new_user):
    user = new_user()
    order_id = order(user)["order"]["order_id"]
    age_order(order_id, 100)
    steps = user.get(f"/api/orders/{order_id}/schedule").json()
    assert [s["status"] for s in steps] == ["PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    user.post(f"/api/orders/{order_id}/cancel")
    assert user.get(f"/api/orders/{order_id}/schedule").json() == []


def test_live_tracking_streams_until_the_order_ends(new_user, monkeypatch):
    monkeypatch.setattr(settings, "order_poll_seconds", 0.05)
    user, stranger = new_user(), new_user()
    order_id = order(user)["order"]["order_id"]
    assert stranger.get(f"/api/orders/{order_id}/events").status_code == 404
    seen = []
    with user.stream("GET", f"/api/orders/{order_id}/events", timeout=20) as response:
        for line in response.iter_lines():
            if line.startswith("data: "):
                seen.append(json.loads(line[6:])["status"])
                if len(seen) == 1:
                    age_order(order_id, 30)
                elif len(seen) == 2:
                    user.post(f"/api/orders/{order_id}/cancel")
    assert seen == ["PLACED", "ACCEPTED", "CANCELLED"]


def test_website_and_mcp_share_one_address(base_url, tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("Genie")
    monkeypatch.setattr(website, "all_directories", [tmp_path])
    assert httpx.get(base_url).text == "Genie"
    assert httpx.get(f"{base_url}/missing.js").status_code == 404
    assert httpx.post(f"{base_url}/mcp", json={}).status_code == 401
