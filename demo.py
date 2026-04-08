"""
demo.py — End-to-end demonstration of rank_skills.

Shows two scenarios:
  1. Shop is open -> buy_item should appear (preconditions met)
  2. Shop is closed -> buy_item should be excluded (hard-fail: shop_open)

NOTE: Mock embeddings are random unit vectors — similarity scores do not
reflect semantic closeness. Ranking order will differ from a real embedding
API. The precondition logic (hard-fail exclusion, pass/fail notes) is the
meaningful part of the output here.
"""

from rank_skills import rank_skills
from skill_schema import FailureMode, SkillDefinition, SkillStatus

# ---------------------------------------------------------------------------
# Skill definitions (normally loaded from YAML / a database)
# ---------------------------------------------------------------------------

OPEN_SHOP = SkillDefinition(
    id="open_shop",
    name="Open Shop",
    description="Opens the shop or merchant interface to browse and purchase items",
    tags=["shop", "ui", "navigation"],
    preconditions={
        "in_game": True,
        "shop_open": False,
        "any_menu_open": False,
    },
    postconditions={"shop_open": True},
    hard_fail_preconditions=[],
    failure_modes=[FailureMode("timeout — shop did not open", "return_to_known_state")],
    status=SkillStatus.LIBRARY,
    game_coverage=["game_a", "game_b"],
)

BUY_ITEM = SkillDefinition(
    id="buy_item",
    name="Buy Item from Shop",
    description="Purchases a specific item from a shop or merchant interface",
    tags=["shop", "economy", "item", "purchase"],
    preconditions={
        "in_game": True,
        "shop_open": True,
        "sufficient_currency": True,
        "item_available": True,
    },
    postconditions={
        "item_in_inventory": True,
        "currency_decreased": True,
    },
    hard_fail_preconditions=["shop_open", "sufficient_currency"],
    requires=["open_shop"],
    failure_modes=[
        FailureMode("insufficient currency", "abort", is_hard_fail=True),
        FailureMode("item not found in shop", "scroll_shop_inventory"),
    ],
    status=SkillStatus.LIBRARY,
    game_coverage=["game_a"],
)

OPEN_INVENTORY = SkillDefinition(
    id="open_inventory",
    name="Open Inventory",
    description="Opens the player's inventory screen to access items",
    tags=["inventory", "ui", "navigation"],
    preconditions={
        "in_game": True,
        "inventory_open": False,
        "any_menu_open": False,
    },
    postconditions={
        "inventory_open": True,
    },
    hard_fail_preconditions=[],
    failure_modes=[
        FailureMode("timeout — inventory did not appear", "return_to_known_state")
    ],
    status=SkillStatus.LIBRARY,
    game_coverage=["game_a", "game_b"],
)

SKILL_DB = [OPEN_SHOP, BUY_ITEM, OPEN_INVENTORY]


def _print_results(task: str, context: list[dict], results: list) -> None:
    print(f"Task:    {task!r}")
    print(f"Context: {context}")
    if not results:
        print("  (no applicable skills found)")
    for skill_id, score, rationale in results:
        print(f"  [{score:.4f}] {skill_id}")
        print(f"           {rationale}")
    print()


if __name__ == "__main__":
    task = "Buy a health potion from the shop"

    print("=" * 60)
    print("Scenario 1: shop is open (shop_button was clicked)")
    print("=" * 60)
    context_shop_open = [
        {
            "type": "ui",
            "element": "shop_button",
            "state": "clicked",
        }
    ]
    _print_results(
        task, context_shop_open, rank_skills(task, context_shop_open, SKILL_DB)
    )

    print("=" * 60)
    print("Scenario 2: shop is closed — buy_item should be excluded")
    print("=" * 60)
    context_no_shop = [
        {
            "type": "state",
            "key": "shop_open",
            "value": False,
        }
    ]
    _print_results(task, context_no_shop, rank_skills(task, context_no_shop, SKILL_DB))

    print("=" * 60)
    print("Scenario 3: insufficient currency — hard-fail zeroes buy_item")
    print("=" * 60)
    context_broke = [
        {
            "type": "ui",
            "element": "shop_button",  # keyword "shop" triggers shop_open state update in _resolve_game_state
            "state": "clicked",  # triggers shop_open=True
        },
        {
            "type": "state",
            "key": "sufficient_currency",
            "value": False,
        },
    ]
    _print_results(task, context_broke, rank_skills(task, context_broke, SKILL_DB))
