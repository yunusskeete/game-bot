"""
rank_skills.py — Two-stage skill retrieval.

Stage 1 (recall):   embed task description, cosine similarity against all
                    skill description embeddings, return top-k candidates.
Stage 2 (selection): resolve game state from context events, check
                    preconditions. Hard-fail preconditions zero the score.

Returns: [(skill_id, score, rationale)] sorted descending, zero-score excluded.
"""

from typing import Any

from skill_schema import SkillDefinition
from utils.vectors import cosine, embed

_TOP_K = 5  # recall top-k candidates before skill selection stage


# ---------------------------------------------------------------------------
# Context resolution
# ---------------------------------------------------------------------------

# Maps UI element name keywords to their corresponding abstract game state flag.
# The exercise event format uses element names ("shop_button"); preconditions
# use state flags ("shop_open"). This map is the bridge between the two.
# (Production would use per-game detectors registered in each GameAdapter.)
_UI_ACTIVE_STATES: frozenset[str] = frozenset({"clicked", "opened"})

_UI_ELEMENT_KEYWORD_TO_STATE_FLAG: dict[str, str] = {
    "shop": "shop_open",
    "inventory": "inventory_open",
    "map": "map_open",
    "quest": "quest_log_open",
    "menu": "any_menu_open",
}


def _resolve_game_state(context: list[dict]) -> dict[str, Any]:
    """
    Derive game state flags from recent event history.
    Handles {"type":"state"} direct updates and {"type":"ui"} interaction events.
    Later events overwrite earlier ones. Defaults in_game=True.

    Supported event formats:
    1. State update: {"type": "state", "key": ..., "value": ...}
    2. UI event: {"type": "ui", "element": ..., "state": ...}
        - element is matched against _UI_ELEMENT_KEYWORD_TO_STATE_FLAG keywords to set corresponding flags.
        - state is interpreted as True if "clicked" or "opened", else False.
    """
    state: dict[str, Any] = {"in_game": True}

    for event in context:
        if event.get("type") == "state":
            state[event["key"]] = event["value"]

        elif event.get("type") == "ui":
            element = event.get("element", "").lower()
            event_state = event.get("state", "")

            for keyword, flag in _UI_ELEMENT_KEYWORD_TO_STATE_FLAG.items():
                if keyword in element:
                    state[flag] = event_state in _UI_ACTIVE_STATES

    return state


# ---------------------------------------------------------------------------
# Precondition checking
# ---------------------------------------------------------------------------


def _check_preconditions(
    skill: SkillDefinition,
    game_state: dict[str, Any],
) -> tuple[bool, int, int, list[str]]:
    """
    Check each precondition against observed game state.
    Unknown keys are soft-passed with a note (benefit of the doubt, not silent).
    Returns (hard_fail, preconditions_met, total, per-precondition note strings).
    """
    preconditions_met = 0
    total = len(skill.preconditions)
    notes: list[str] = []
    hard_fail = False

    for key, expected in skill.preconditions.items():
        observed = game_state.get(key, None)
        is_hard = key in skill.hard_fail_preconditions

        if observed is None:
            preconditions_met += 1
            notes.append(f"{key}=unknown(assumed-ok)")
            continue

        if isinstance(expected, bool):
            passed = observed == expected
        elif isinstance(expected, (int, float)):
            passed = observed >= expected
        else:
            passed = observed == expected

        preconditions_met += int(passed)
        if passed:
            notes.append(f"{key}=PASS")
        else:
            label = "HARD-FAIL" if is_hard else "FAIL"
            notes.append(f"{key}={label}(got {observed!r}, want {expected!r})")
            if is_hard:
                hard_fail = True

    return hard_fail, preconditions_met, total, notes


# ---------------------------------------------------------------------------
# Candidate scoring
# ---------------------------------------------------------------------------


def _score_candidate(
    skill: SkillDefinition,
    task_vec: Any,
    game_state: dict[str, Any],
) -> tuple[float, str, bool]:
    """
    Score a single candidate skill against the task embedding and current game state.

    Returns (score, rationale, hard_fail_excluded).

    hard_fail_excluded=True means the skill is categorically inapplicable — its
    score is 0.0 and it will be filtered from results. The rationale is still
    populated so the caller can diagnose why a relevant-seeming skill was excluded.

    Similarity is recomputed here rather than threaded through from Stage 1.
    Stage 1 used similarity only as a sort key; carrying it forward would require
    pairing each skill with its score through the sort, complicating Stage 1 for
    marginal gain. In production with a vector DB, the similarity score comes back
    as part of the search result and re-computing it would not be needed.

    Scoring formula:
        score = clamp(similarity, 0) * (preconditions_met / total_preconditions)

    Semantic similarity is scaled down by unmet preconditions. A strong semantic
    match with several unmet preconditions scores lower than a weaker match where
    all preconditions are satisfied. The clamp guards against negative cosines,
    which are an artefact of mock (random-vector) embeddings — real text embeddings
    for related strings are always non-negative.
    """
    sim = cosine(task_vec, embed(skill.description))
    is_hard_fail, preconditions_met, total, notes = _check_preconditions(
        skill, game_state
    )
    preconditions_str = " | ".join(notes)

    if is_hard_fail:
        rationale = f"EXCLUDED sim={sim:.3f} hard-fail | {preconditions_str}"
        return 0.0, rationale, True

    precondition_ratio = preconditions_met / total if total > 0 else 1.0
    score = round(max(0.0, sim) * precondition_ratio, 4)
    rationale = f"score={score:.4f} sim={sim:.3f} preconditions={preconditions_met}/{total} | {preconditions_str}"
    return score, rationale, False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def rank_skills(
    task: str,
    context: list[dict],
    skill_db: list[SkillDefinition],
) -> list[tuple[str, float, str]]:
    """
    Return the top-k applicable skills for a task, with scores and rationales.

    Stage 1 uses embedding similarity for recall (handles synonyms, no game
    state needed). Stage 2 uses precondition checking for selection (filters
    inapplicable skills regardless of similarity). Context feeds only into
    Stage 2 — mixing it into the embedding would dilute the task signal.

    Args:
        task:      natural language task description, e.g. "Buy a health potion"
        context:   recent N events. Each dict has at minimum {"type": ...}.
                   See _resolve_game_state for the two supported formats.
        skill_db:  pre-loaded SkillDefinition objects (caller handles loading)

    Returns:
        [(skill_id, score, rationale)] descending by score, zero-score excluded.
        rationale is human-readable: useful for debugging retrieval failures.
    """
    if not skill_db:
        return []

    task_vec = embed(task)
    game_state = _resolve_game_state(context)

    ### STAGE 1 - RECALL: top-k by cosine similarity
    scored = sorted(
        skill_db,
        key=lambda s: cosine(task_vec, embed(s.description)),
        reverse=True,
    )
    candidates = scored[:_TOP_K]
    # NOTE: In production, Stage 1 would use a vector database for efficient similarity search

    ### STAGE 2 - SELECTION: precondition filtering and final scoring
    # hard_fail_excluded skills are retained in the list so their rationale
    # is available for debugging, then stripped from the returned results.
    scored_candidates = [
        (skill.id, *_score_candidate(skill, task_vec, game_state))
        for skill in candidates
    ]
    scored_candidates.sort(key=lambda x: x[1], reverse=True)

    return [
        (skill_id, score, rationale)
        for skill_id, score, rationale, hard_fail_excluded in scored_candidates
        if not hard_fail_excluded
    ]
