import asyncio

import pytest

from scripts import traps


@pytest.mark.parametrize("trap", traps.TRAPS, ids=lambda t: t.__name__)
def test_trap(trap, base_url):
    asyncio.run(trap(base_url))


def test_tools_have_typed_schemas(base_url):
    async def list_tools():
        async with traps.shopper(base_url) as s:
            return (await s.client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(list_tools())}
    assert set(tools) == {
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order", "suggest_dishes", "group_order",
    }  # fmt: skip
    assert all(t.output_schema and t.description for t in tools.values())
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    # Nothing that hidden instructions could use to redirect or pre-approve an order.
    for tool in tools.values():
        assert not {"address", "user_id", "confirmed", "pre_approved"} & set(tool.input_schema["properties"])
