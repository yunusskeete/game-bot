# Skill Schema (Task 1)

## Design Rationale

A skill is defined at TWO levels:
- **SkillDefinition**: abstract, game-agnostic. What the skill IS.
- **GameAdapter**: concrete, game-specific. How to DO it in a given game.

This separation is what enables reuse. The SkillDefinition lives in the
Skill Library forever. GameAdapters are added incrementally as the agent
encounters new games.

## Schema
```python
from dataclasses import dataclass, field
from typing import Any
from enum import Enum

class SkillStatus(str, Enum):
    CANDIDATE  = "candidate"   # proposed, not yet validated
    VALIDATED  = "validated"   # N successes in at least one game
    LIBRARY    = "library"     # confirmed reuse in ≥1 additional game
    DEPRECATED = "deprecated"  # success_rate dropped below threshold

@dataclass
class FailureMode:
    pattern: str               # human-readable description of the failure
    recovery: str | list[str]  # skill_id, "return_to_known_state", or "abort"
    is_hard_fail: bool = False  # if True, abort immediately without retry;
                                # used by rank_skills to zero the score when
                                # the precondition that prevents this failure
                                # is not met

@dataclass
class SkillDefinition:
    """
    Abstract, game-agnostic definition of a skill.

    Postconditions vs termination_conditions:
    postconditions: state guarantees after success. Used by the planner to
      chain skills and detect completion. May include side-effects that are
      inferred rather than directly observed (e.g. currency_decreased).
      The executor checks postconditions directly.

    Precondition values may be bool, numeric (evaluated as >=), or string
    (evaluated as equality). In MVP, most game states are modelled as bool
    flags; numeric conditions (currency >= 50) are intentionally rare and
    handled by the precondition checker via type inspection.
    """
    # Identity
    id: str                        # e.g. "open_inventory"
    name: str                      # human-readable
    description: str               # used for embedding retrieval
    tags: list[str]                # semantic categories e.g. ["inventory", "ui"]

    # Contract
    preconditions: dict[str, Any]  # game state that must be true before execution
                                   # e.g. {"in_game": True, "menu_open": False}
    postconditions: dict[str, Any] # state guarantees after success; planner uses
                                   # these to chain skills and detect completion

    # Inputs
    required_observations: list[str]  # abstract observation names this skill
                                      # needs at runtime, e.g.
                                      # ["shop_panel_visible", "item_price_text"]
                                      # GameAdapter.observation_map resolves these
                                      # to game-specific detectors
    goal_params: list[str]            # runtime parameters e.g. ["item_name", "quantity"]

    # Composition
    requires: list[str]            # skill_ids that must run first
                                   # invariant: this graph must be acyclic —
                                   # enforced at write time (DFS visited-set check)
    conflicts_with: list[str]      # skill_ids that block this one (mutex UI states)

    # Failure handling
    failure_modes: list[FailureMode]
    max_retries: int = 2

    # Library metadata
    status: SkillStatus = SkillStatus.CANDIDATE
    success_rate: float = 0.0
    game_coverage: list[str] = field(default_factory=list)
    version: str = "0.0.1"
    failure_notes: list[str] = field(default_factory=list)
    # Failure notes are never deleted. A skill with known failure modes is
    # more useful than a missing skill — notes give the planner context
    # for when and why to avoid or retry a skill.

@dataclass
class GameAdapter:
    skill_id: str
    game_id: str                   # e.g. "game_a", "game_b"

    # Grounding: how abstract intent maps to this game's interface
    action_sequence: list[dict]     # concrete steps e.g. [{"type": "keypress", "key": "I"}]
    ui_selectors: dict[str, Any]    # how to find relevant UI elements in this game
    observation_map: dict[str, str] # abstract observation name → game-specific detector
                                    # resolves SkillDefinition.required_observations
                                    # e.g. {"inventory_open": "detect_inventory_panel"}

    # Reliability data
    validated_count: int = 0
    notes: str = ""
```

## Four Example Skills

### 1. open_inventory
```yaml
id: open_inventory
name: Open Inventory
description: Opens the player's inventory screen to access items
tags: [inventory, ui, navigation]

preconditions:
  in_game: true
  inventory_open: false
  any_menu_open: false    # can't open inventory if another menu is blocking
                          # NOTE: detecting "all menus closed" is hard under
                          # partial observability; this is a known assumption.
                          # The adapter's observation_map points to a game-
                          # specific "no_overlay_visible" detector.

postconditions:
  inventory_open: true

requires: []
conflicts_with: [open_map, open_quest_log, open_shop]

required_observations: [inventory_panel_visible]
goal_params: []

failure_modes:
  - pattern: "menu already open"
    recovery: "close_current_menu"
    is_hard_fail: false
  - pattern: "timeout — inventory did not appear"
    recovery: "return_to_known_state"
    is_hard_fail: false

status: library
game_coverage: [game_a, game_b]
```

**Generalisation:** The abstract skill is identical across games. Only the
adapter differs — Game A uses keypress "I", Game B uses tap on a backpack
icon. The precondition `any_menu_open: false` is what prevents the agent
from trying to open inventory while already in a shop.

---

### 2. select_item
```yaml
id: select_item
name: Select Item in Inventory
description: Highlights or focuses a specific item in the open inventory list
tags: [inventory, navigation, item]

preconditions:
  in_game: true
  inventory_open: true
  item_in_inventory: true

postconditions:
  item_selected: true

requires: [open_inventory]
conflicts_with: []

required_observations: [inventory_item_list, item_highlight_state]
goal_params:
  - item_name             # e.g. "iron_sword"


failure_modes:
  - pattern: "item not found in inventory list"
    recovery: "scroll_inventory then retry once"
    is_hard_fail: false
  - pattern: "selection highlight not appearing"
    recovery: "return_to_known_state"
    is_hard_fail: false

status: validated
game_coverage: [game_a]
```

**Generalisation:** In Game A, selection is a single click. In Game B it
may be a directional pad highlight. The adapter handles this; the abstract
skill stays stable. `equip_item` declares `item_selected: true` as a
precondition and lists `select_item` in its `requires` — the planner builds
the chain automatically.

---

### 3. buy_item
```yaml
id: buy_item
name: Buy Item from Shop
description: Purchases a specific item from a shop or merchant interface
tags: [shop, economy, item, purchase]

preconditions:
  in_game: true
  shop_open: true           # hard-fail: pointless without shop
  sufficient_currency: true # hard-fail: cannot succeed without funds
  item_available: true      # item must exist in shop inventory

postconditions:
  item_in_inventory: true   # planner uses this to chain skills
  currency_decreased: true  # side-effect; inferred, not directly observed

requires: [open_shop]
conflicts_with: []

required_observations: [shop_panel_visible, item_price_text, currency_display]
goal_params:
  - item_name              # e.g. "health_potion"
  - quantity               # e.g. 1


failure_modes:
  - pattern: "insufficient currency"
    recovery: "abort"
    is_hard_fail: true
  - pattern: "item not found in shop"
    recovery: "scroll_shop_inventory"
    is_hard_fail: false
  - pattern: "confirmation dialog not appearing"
    recovery: "click_buy_button again after 1s delay"
    is_hard_fail: false

status: library
game_coverage: [game_a]     # not yet validated in game_b
```

**Generalisation:** `open_shop` is a separate skill in `requires`. The agent
never tries to buy without checking `shop_open: true`. `sufficient_currency`
and `item_available` are hard-fail preconditions — if either fails, the score
is zeroed by the retrieval stage and the planner is surfaced the failure
rather than attempting execution.

---

### 4. equip_item
```yaml
id: equip_item
name: Equip Item from Inventory
description: Equips a selected item from the inventory to the active or equipment slot
tags: [inventory, equipment, combat, item]

preconditions:
  in_game: true
  inventory_open: true
  item_in_inventory: true
  item_selected: true       # resolved by select_item; see requires below

postconditions:
  item_equipped: true
  inventory_open: true      # inventory typically stays open after equipping

requires: [open_inventory, select_item]
conflicts_with: []

required_observations: [inventory_item_list, equipment_slot_state]
goal_params:
  - item_name               # e.g. "iron_sword"
  - slot                    # optional: "main_hand", "off_hand", "armor"


failure_modes:
  - pattern: "item not equippable in target slot"
    recovery: "abort"
    is_hard_fail: true
  - pattern: "item disappeared from inventory during execution"
    recovery: "re-scan inventory then retry"
    is_hard_fail: false
  - pattern: "equip animation not completing"
    recovery: "wait 500ms then verify postcondition"
    is_hard_fail: false

status: validated
game_coverage: [game_a]
```

**Generalisation:** `requires: [open_inventory, select_item]` means the
planner builds the chain `open_inventory → select_item → equip_item`
automatically. The abstract skill stays stable across games; Game B's adapter
handles the different equip gesture.
