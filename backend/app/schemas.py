"""Typed inputs and outputs, shared by the REST API and the MCP tools."""

import unicodedata
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, model_validator

from .config import CITY_ALIASES, CITY_CENTRES
from .rules import normalise_allergens, normalise_diet


def normalise_city(city: str) -> str:
    key = city.strip().lower()
    name = CITY_ALIASES.get(key, key.title())
    if name not in CITY_CENTRES:
        raise ValueError(f"city must be one of {', '.join(CITY_CENTRES)}")
    return name


def clean_name(name: str) -> str:
    """A person's name: letters, spaces and . ' - only, and short. Leaves no room to smuggle instructions to a model."""
    kept = "".join(c for c in name if unicodedata.category(c)[0] in "LM" or c in " .'-")
    return " ".join(kept.split()[:3])[:24].strip()


def person_name(name: str) -> str:
    if not name.strip() or clean_name(name) != " ".join(name.split()):
        raise ValueError("Use a short name: up to three words and 24 letters")
    return clean_name(name)


Diet = Annotated[str, AfterValidator(normalise_diet)]
City = Annotated[str, AfterValidator(normalise_city)]
Allergens = Annotated[
    list[Annotated[str, Field(max_length=40)]], Field(max_length=20), AfterValidator(normalise_allergens)
]

# ---------- accounts ----------


class EvalProfile(BaseModel):
    diet: Diet
    allergens: Allergens = []
    city: City
    budget: int | None = Field(None, gt=0)


class Profile(EvalProfile):
    name: str = Field("", max_length=80)
    address: str = Field(min_length=3, max_length=300)
    lat: float | None = Field(None, description="Leave out to use the city centre")
    lng: float | None = None

    @model_validator(mode="after")
    def fill_location(self):
        centre = CITY_CENTRES[self.city]
        if self.lat is None or self.lng is None:
            self.lat, self.lng = centre
        elif abs(self.lat - centre[0]) > 0.5 or abs(self.lng - centre[1]) > 0.5:
            raise ValueError(f"lat/lng is not in {self.city}")
        return self


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Signup(Login):
    profile: Profile


class LoginOut(BaseModel):
    profile: Profile


class TokenOut(BaseModel):
    token: str
    expires_at: datetime


# ---------- catalogue ----------


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str] = Field(description="As labelled by the restaurant. A missing label is not a promise")
    unconfirmed: list[str] = Field(
        [], description="Allergens it may contain though the label doesn't say, and why. Tell anyone who asks"
    )
    warning: str | None = Field(
        None, description="Something this user avoids may be in it. Tell them, and let them decide, before adding it"
    )
    rating: float
    eta_minutes: int | None = Field(description="Prep plus travel time; null if it can't be delivered to this user")
    orderable: bool
    not_orderable_reason: str | None = None
    matched_because: str | None = Field(
        None, description="Set when the dish answers the search by what it is, not by its name, such as 'is curry'"
    )


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int = Field(description="1 (cheap) to 4 (expensive)")
    open_hours: str
    is_open: bool
    distance_km: float


class RestaurantMatch(RestaurantOut):
    eta_minutes: int = Field(description="Fastest matching dish: prep plus travel time")
    matching_dish_count: int
    top_dishes: list[DishOut]


class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]
    total_restaurants: int
    hidden_unsafe: dict[str, int] = Field(
        description="Dishes that matched but were hidden for this user's safety, counted by reason"
    )
    notes: list[str]


class Suggestion(DishOut):
    restaurant_id: str
    restaurant_name: str
    because: str = Field(description="Why this was suggested")


class Suggestions(BaseModel):
    based_on: str
    dishes: list[Suggestion]
    notes: list[str]


class Menu(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]
    notes: list[str]


# ---------- cart and orders ----------


class CartItemIn(BaseModel):
    dish_id: str
    quantity: int = 1
    avoid_allergens: Allergens = []
    replace_cart: bool = False


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int
    problem: str | None = Field(None, description="Set if this item can no longer be ordered")
    warning: str | None = Field(None, description="Tell the user this before they say yes")


class TasteTest(BaseModel):
    allergen: str
    result: Literal["not_listed", "labelled", "unconfirmed", "no_label_exists"]
    note: str


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    total: int = Field(description="Rupees. Delivery is free and tax is included")
    eta_minutes: int | None
    avoid_allergens: list[str] = Field(description="Allergens blocked for this order, from the profile and this chat")
    taste_test: list[TasteTest] = Field(
        description="What was checked for each avoided allergen. not_listed does not promise it is free of it"
    )
    budget: int | None = Field(description="The user's usual budget for one order")
    notes: list[str]


class PreviewIn(BaseModel):
    max_total: int | None = Field(None, gt=0)
    approved_total: int | None = Field(None, gt=0)


class PreviewOut(BaseModel):
    status: Literal["ready", "needs_budget_approval"]
    message: str
    confirmation_id: str | None = Field(description="Pass to place_order after the user says yes; null until ready")
    expires_at: datetime | None
    cart: CartOut
    delivery_address: str


class PlaceIn(BaseModel):
    confirmation_id: str


Status = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class StatusEvent(BaseModel):
    status: Status
    at: datetime


class OrderOut(BaseModel):
    order_id: str
    status: Status
    restaurant_name: str
    items: list[CartLine]
    total: int
    delivery_address: str
    eta_minutes: int
    placed_at: datetime
    history: list[StatusEvent]
    can_cancel: bool
    group_code: str | None = Field(None, description="Set if this was a group order")


class PlaceOut(BaseModel):
    status: Literal["placed", "needs_reconfirmation"]
    message: str
    order_id: str | None = Field(None, description="For track_order and cancel_order. Only once the order is placed")
    order: OrderOut | None = None
    confirmation_id: str | None = Field(None, description="A new id, only for needs_reconfirmation")
    expires_at: datetime | None = None


# ---------- group orders ----------


class GroupStart(BaseModel):
    restaurant_id: str


class GroupJoin(BaseModel):
    name: Annotated[str, Field(max_length=80), AfterValidator(person_name)]
    diet: Diet
    allergens: Allergens = []


class GroupItemIn(BaseModel):
    dish_id: str
    quantity: int = 1
    shared: bool = Field(False, description="For everyone. It must be safe for everyone, and the cost is split")


class GroupReady(BaseModel):
    ready: bool


class GroupLine(CartLine):
    added_by: str
    mine: bool


class GroupPerson(BaseModel):
    """What the others see. It deliberately has no diet and no allergens."""

    id: int
    name: str
    is_host: bool
    ready: bool
    items: list[GroupLine]
    owes: int = Field(description="Rupees: their own dishes plus an equal part of the shared ones")


class GroupMe(BaseModel):
    id: int
    name: str
    is_host: bool
    ready: bool
    diet: str
    allergens: list[str]
    not_for_you: list[str] = Field(description="Other people's dishes with something this person is allergic to")


class GroupOrder(BaseModel):
    status: Status
    placed_at: datetime
    eta_minutes: int


class GroupOut(BaseModel):
    code: str
    status: Literal["open", "placed", "cancelled", "expired"]
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    host_name: str
    people: int
    expires_at: datetime
    # The rest is only for people who have joined.
    me: GroupMe | None = None
    members: list[GroupPerson] = []
    shared: list[GroupLine] = []
    total: int = 0
    order: GroupOrder | None = None
    order_id: str | None = Field(None, description="Only for the host, who can track and cancel it")


class GroupLink(BaseModel):
    """What an assistant sees. The host orders on the page, where every person's part is shown."""

    link: str
    restaurant_name: str
    people: list[str]
    still_choosing: list[str]
    total: int
    message: str
