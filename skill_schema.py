"""
skill_schema.py - Skill Library data model.

Two-layer design:
  SkillDefinition: abstract, game-agnostic. What the skill IS.
  GameAdapter:     concrete, game-specific. How to DO it in a given game.

This separation is why cross-game reuse is possible. SkillDefinitions live
in the library forever; GameAdapters are added incrementally per new game.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SkillStatus(str, Enum):
    CANDIDATE = "candidate"  # proposed, not yet validated
    VALIDATED = "validated"  # N successes in at least one game
    LIBRARY = "library"  # confirmed reuse in ≥1 additional game
    DEPRECATED = "deprecated"  # success_rate dropped below threshold


@dataclass
class FailureMode:
    """
    A named failure pattern with a recovery strategy.

    is_hard_fail: if True, this failure mode maps to a precondition whose
    absence makes the skill impossible to succeed. rank_skills zeros the
    score when any hard-fail precondition is not met. The corresponding
    precondition key must also appear in SkillDefinition.hard_fail_preconditions.
    """

    pattern: str  # human-readable failure description
    recovery: str | list[str]  # skill_id, "return_to_known_state", or "abort"
    is_hard_fail: bool = False


@dataclass
class SkillDefinition:
    """
    Abstract, game-agnostic definition of a skill.

    NOTE - Precondition values:
      bool    - equality check (observed == expected)
      numeric - lower-bound check (observed >= expected)
      str     - equality check (observed == expected)

    For simplicity, most conditions are bool flags.
    """

    ### IDENTITY
    id: str  # e.g. "open_inventory"
    name: str
    description: str  # used for embedding retrieval
    tags: list[str]  # semantic categories, e.g. ["inventory", "ui"]

    ### CONTRACT
    # game state that must be true before execution
    preconditions: dict[str, Any]
    # (outputs) state guarantees after success; planner uses these to chain skills and detect completion
    postconditions: dict[str, Any]

    # hard_fail_preconditions: subset of preconditions keys whose absence makes
    # the skill impossible. rank_skills zeroes the score if any are unmet.
    # Must correspond to a FailureMode with is_hard_fail=True in failure_modes.
    hard_fail_preconditions: list[str] = field(default_factory=list)

    ### INPUTS
    required_observations: list[str] = field(default_factory=list)
    # Abstract observation names this skill needs at runtime
    # e.g. ["shop_panel_visible", "item_price_text"].
    # GameAdapter.observation_map resolves these to game-specific detectors.
    goal_params: list[str] = field(default_factory=list)

    ### COMPOSITION
    requires: list[str] = field(default_factory=list)
    # Skill IDs that must complete before this skill runs.
    # Invariant: the requires graph must be acyclic - enforced at write time.
    conflicts_with: list[str] = field(default_factory=list)

    ### FAILURE HANDLING
    failure_modes: list[FailureMode] = field(default_factory=list)
    max_retries: int = 2

    ### LIBRARY METADATA
    status: SkillStatus = SkillStatus.CANDIDATE
    success_rate: float = 0.0
    game_coverage: list[str] = field(default_factory=list)
    version: str = "0.0.1"
    failure_notes: list[str] = field(default_factory=list)
    # Failure notes are never deleted.
    # (A skill with known failure modes is more useful than a missing skill.)


@dataclass
class GameAdapter:
    """
    Game-specific grounding for an abstract SkillDefinition.

    One adapter per (skill_id, game_id) pair. Added incrementally as the
    agent encounters new games - the SkillDefinition never changes.
    """

    skill_id: str
    game_id: str

    # concrete steps, e.g. [{"type": "keypress", "key": "I"}]
    action_sequence: list[dict]
    ui_selectors: dict[str, Any]  # how to locate relevant UI elements in this game
    # abstract observation name → game-specific detector
    # resolves SkillDefinition.required_observations
    observation_map: dict[str, str]

    validated_count: int = 0
    notes: str = ""
