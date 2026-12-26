"""Writes data/triplets.jsonl: facts about each kind of dish as subject, predicate, object.

    uv run python -m scripts.build_graph

Cuisine, allergens, diet and spice come from the dataset. Ingredients, form and meal times are not in the
dataset, so they are written by hand below and only shape suggestions.

Doubts about missing labels are the exception: they can block a dish, so each one names its source.
"""

import json
from collections import defaultdict
from pathlib import Path

from app.evidence import base_name

DATA = Path(__file__).parent.parent / "data"

# dish: main ingredients | form and taste | when people usually eat it
BY_HAND = {
    "Aloo Paratha": "potato wheat | bread | breakfast lunch dinner",
    "Bhel Puri": "puffed_rice potato | chaat tangy | snack",
    "Butter Chicken": "chicken tomato | curry creamy | lunch dinner",
    "Chettinad Chicken": "chicken | curry peppery | lunch dinner",
    "Chicken Kathi Roll": "chicken wheat | roll | snack lunch dinner",
    "Chilli Paneer": "paneer | stir_fry saucy | snack dinner",
    "Chocolate Brownie": "chocolate | cake sweet | dessert",
    "Chole Bhature": "chickpea wheat | bread curry | breakfast lunch",
    "Crab Masala": "crab | curry coastal | lunch dinner",
    "Dabeli": "potato bread | street_bun tangy | snack",
    "Dal Makhani": "lentil | curry creamy | lunch dinner",
    "Egg Biryani": "egg rice | biryani | lunch dinner",
    "Egg Fried Rice": "egg rice | fried_rice | lunch dinner",
    "Fish Fry": "fish | fried coastal | snack lunch dinner",
    "Fruit Custard": "fruit milk | pudding sweet | dessert",
    "Grilled Chicken Bowl": "chicken | bowl light | lunch dinner",
    "Gulab Jamun": "milk | syrupy sweet | dessert",
    "Hyderabadi Chicken Biryani": "chicken rice | biryani | lunch dinner",
    "Idli Sambar": "rice lentil | steamed light | breakfast snack",
    "Jeera Rice": "rice | plain_rice | lunch dinner",
    "Kadai Paneer": "paneer capsicum | curry | lunch dinner",
    "Kung Pao Chicken": "chicken | stir_fry saucy | lunch dinner",
    "Lemon Rice": "rice | plain_rice tangy | breakfast lunch",
    "Masala Dosa": "rice lentil potato | dosa crisp | breakfast snack dinner",
    "Medu Vada": "lentil | fried crisp | breakfast snack",
    "Millet Khichdi": "millet lentil | one_pot light | lunch dinner",
    "Mutton Biryani": "mutton rice | biryani | lunch dinner",
    "Mysore Masala Dosa": "rice lentil potato | dosa crisp | breakfast snack dinner",
    "Paneer Biryani": "paneer rice | biryani | lunch dinner",
    "Paneer Butter Masala": "paneer tomato | curry creamy | lunch dinner",
    "Paneer Tikka Salad": "paneer | salad light | lunch dinner",
    "Pani Puri": "potato wheat | chaat tangy crisp | snack",
    "Pav Bhaji": "potato bread | street_bun saucy | snack dinner",
    "Peanut Chikki": "peanut jaggery | brittle sweet | snack dessert",
    "Prawn Curry": "prawn | curry coastal | lunch dinner",
    "Quinoa Salad": "quinoa | salad light | lunch dinner",
    "Rasmalai": "milk | syrupy sweet | dessert",
    "Rava Upma": "semolina | one_pot light | breakfast",
    "Rogan Josh": "mutton | curry | lunch dinner",
    "Schezwan Fried Rice": "rice | fried_rice saucy | lunch dinner",
    "Sprouts Chaat": "sprouts | chaat light tangy | breakfast snack",
    "Vada Pav": "potato bread | street_bun fried | breakfast snack",
    "Veg Dum Biryani": "vegetables rice | biryani | lunch dinner",
    "Veg Hakka Noodles": "vegetables noodles | stir_fry | lunch dinner",
    "Veg Manchurian": "vegetables | saucy fried | snack dinner",
    "Veg Thali (Coastal)": "rice vegetables coconut | thali coastal | lunch dinner",
}


# ingredient: (allergen it usually contains, where that is written down)
INGREDIENTS = {
    "papdi": ("gluten", "https://en.wikipedia.org/wiki/Papri_chaat"),
    "soy sauce": ("gluten", "https://coeliac.org.uk/frequently-asked-questions/is-chinese-soy-sauce-gluten-free"),
}
# dish: an ingredient it often has, https://en.wikipedia.org/wiki/Bhelpuri
OFTEN_HAS = {"Bhel Puri": "papdi"}


def often_has(name: str, cuisines: set[str], allergens: list[str]) -> str | None:
    """A Chinese dish the restaurant itself labels with soy most likely has soy sauce. That is read from the data."""
    return "soy sauce" if "Chinese" in cuisines and "soy" in allergens else OFTEN_HAS.get(name)


def spice_word(level: float) -> str:
    return "mild" if level < 1.5 else "medium" if level < 3 else "hot"


def triplets() -> list[tuple[str, str, str]]:
    cuisine = {r["id"]: r["cuisine"] for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
    kinds = defaultdict(list)
    for dish in json.loads((DATA / "dishes.json").read_text(encoding="utf-8")):
        kinds[base_name(dish["name"])].append(dish)
    assert kinds.keys() == BY_HAND.keys(), kinds.keys() ^ BY_HAND.keys()

    facts = []
    for name, dishes in sorted(kinds.items()):
        ingredients, form, meals = (part.split() for part in BY_HAND[name].split("|"))
        facts += [(name, "cuisine", c) for c in sorted({cuisine[d["restaurant_id"]] for d in dishes})]
        facts += [(name, "diet", dishes[0]["veg_type"])]
        facts += [(name, "spice", spice_word(sum(d["spice_level"] for d in dishes) / len(dishes)))]
        facts += [(name, "contains_allergen", a) for a in dishes[0]["allergens"]]
        facts += [(name, "made_with", i) for i in ingredients]
        facts += [(name, "is_a", f) for f in form]
        facts += [(name, "eaten_at", m) for m in meals]
        if item := often_has(name, {cuisine[d["restaurant_id"]] for d in dishes}, dishes[0]["allergens"]):
            facts += [(name, "often_has", item)]
    for item, (allergen, source) in INGREDIENTS.items():
        facts += [(item, "usually_contains", allergen), (item, "source", source)]
    return facts


if __name__ == "__main__":
    lines = [json.dumps({"s": s, "p": p, "o": o}) for s, p, o in triplets()]
    (DATA / "triplets.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(lines)} triplets")
