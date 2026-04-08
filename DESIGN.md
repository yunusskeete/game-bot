# Skill Library - Technical Design Document

---

## Overview

This document covers Tasks 1-5 from the exercise brief. The system is a Skill
Library for a cross-game progression bot: a repository of reusable, abstract
skills that can be retrieved and executed in new games with minimal adaptation.

**Deliverables:**
- This document
- [`skill_schema.py`](skill_schema.py) - Task 1: data model
- [`rank_skills.py`](rank_skills.py) - Task 3: retrieval implementation
- [`skills/`](skills/) - four example skill definitions in YAML
- [`demo.py`](demo.py) - runnable demonstration of Task 3 (```python demo.py```)

**Prior art reviewed:** Voyager (MineDojo), Cradle (BAAI), SkillRL, TITAN MMORPG
agent. See [`docs/RESEARCH_NOTES.md`](docs/RESEARCH_NOTES.md) for findings.

---

## Task 1: Skill Definition

### The Core Problem

A skill must be reusable across games despite the different UI patterns - e.g. "Open inventory" in Game A is a keypress but in Game B it is tapping a backpack UI icon.
For reusability across games, the skill must be an abstract representation that separates *what is achieved* (game-agnostic) from *how it is achieved* (game-specific).

### Two-Layer Design - Skill Definition and Game Adapter

A skill exists at two levels:

1. **`SkillDefinition`** - abstract and game-agnostic. Stored permanently in the
library. Describes intent, preconditions, postconditions, and failure modes
in terms of abstract game state flags, not game-specific UI.

1. **`GameAdapter`** - concrete, game-specific. One adapter per `(skill_id,
game_id)` pair. Contains action sequences, UI selectors, and a map from
abstract observation names to game-specific detectors. Added incrementally
as the agent encounters new games.

This separation is why reuse is possible. When the agent encounters Game B,
only a new `GameAdapter` needs to be written - the `SkillDefinition` is
unchanged. See [`skill_schema.py`](skill_schema.py) for the full
implementation.

### Schema Fields

```
SkillDefinition
  Identity:         id, name, description (used for embedding retrieval), tags
  Contract:         preconditions, postconditions, hard_fail_preconditions
  Inputs:           required_observations, goal_params
  Composition:      requires (skill IDs), conflicts_with
  Failure handling: failure_modes (typed FailureMode dataclass), max_retries
  Library metadata: status, success_rate, game_coverage, version, failure_notes
```

**Preconditions** are `dict[str, Any]` where values are bool (equality), numeric (lower-bound `>=`), or string (equality). 
MVP uses mostly bool flags for simplicity.

**`hard_fail_preconditions`** - a subset of precondition keys whose absence makes the skill impossible to complete. 
When any hard-fail precondition is unmet, [`rank_skills`](rank_skills.py) zeroes the score for the skill, preventing inapplicable (but semantically similar) skills from appearing in results.

**`postconditions`** serve dual purpose: the planner uses them to chain skills
(one skill's postcondition satisfies another's precondition), and the executor
checks them to detect completion.

**`failure_notes`** are never deleted. A skill with documented failure modes
is more useful than a missing skill - the planner can use them to decide when
to avoid or retry.

**`requires`** links to skill IDs that must complete before this skill runs.
The graph must be acyclic - enforced at write time (e.g. DFS visited-set check). 
Silent cycles cause unbounded planner recursion.

### Four Example Skills

Full YAML definitions are in [`skills/`](skills/). Summary of cross-game
generalisation:

1. **`open_inventory`** - Game A: keypress `I`. Game B: tap backpack icon.
`any_menu_open: false` prevents execution while another menu is blocking.
The precondition is a known assumption under partial observability: detecting "all menus are closed" requires a game-specific `no_overlay_visible` detector in the `GameAdapter.observation_map`.

1. **`select_item`** - Game A: single click. Game B: directional pad highlight.
The link between them is in `equip_item`'s `requires: [open_inventory, select_item]` - not a programmatic `produces`->`requires` matching mechanism, which was rejected as premature.

1. **`buy_item`** - `shop_open` and `sufficient_currency` are hard-fail preconditions: without them, the skill cannot succeed regardless of execution quality.

1. **`equip_item`** - `requires: [open_inventory, select_item]` means the
planner automatically builds the full chain. The abstract skill is stable;
Game B's adapter handles the different equip gesture.
Precondition `item_selected: true` is a postcondition of `select_item` that his skill depends on.

---

## Task 2: Skill Discovery and Storage

### Proposing Candidate Skills

New skills are proposed from demonstration trajectories using the following
pipeline. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for full detail.

1. **Segment by UI events** - `{"type": "ui", "element": X, "state":
   "clicked"}` events are natural skill boundaries. A new UI element type
   encountered in a trajectory is a candidate skill boundary.
2. **Extract pre/postconditions** - observe game state at segment start
   (preconditions) and end (postconditions).
3. **Propose via LLM** - send the segment summary to an LLM to name the
   skill and formalise pre/postconditions as structured YAML.
4. **Deduplicate** - embed the proposed skill description and compare against
   existing library entries. Cosine similarity > 0.92 triggers a merge rather
   than a new entry. This prevents synonym explosion (`buy_health_potion` vs
   `purchase_potion`). The threshold is conservative; tunable once more library
   entries exist.
5. **Cycle check** - verify that the proposed skill's `requires` graph is
   acyclic before writing to the library (3-line DFS check).

### Validation and Promotion

Skills are promoted through four lifecycle states:

```
CANDIDATE  -> proposed, not yet validated
VALIDATED  -> N successes in at least one game
LIBRARY    -> confirmed reuse in >=1 additional game
DEPRECATED -> success_rate dropped below threshold
```

Promotion to VALIDATED requires N=3 successes. (N=3 is a heuristic; the real
requirement is diversity of starting conditions, not raw count.) A production
system would track condition diversity explicitly.

Skills are rarely deleted. Deprecated skills retain their `failure_notes` and can be promoted again if a better adapter is written.

### Cross-Game Generalisation Examples

| Skill | Game A | Game B |
|---|---|---|
| `open_inventory` | Keypress `I` | Tap backpack icon |
| `buy_item` | Click item -> click "Buy" button | Drag item to cart -> confirm |
| `equip_item` | Right-click item -> "Equip" | Hold item -> press `X` |

The abstract `SkillDefinition` is unchanged between games. 
Only the `GameAdapter` differs.

### Preventing Library Rot

- `success_rate` is tracked per skill. Skills below a configurable threshold are automatically moved to DEPRECATED.
- `failure_notes` accumulate context on what failed and when.
- The deduplication step at candidate creation prevents the library growing with near-duplicate skills that dilute retrieval quality.
- Regression testing (Task 5, metric 6) catches skills whose behaviour regresses after library updates.

---

## Task 3: Skill Retrieval

### Implementation

See [`rank_skills.py`](rank_skills.py). The public interface is:

```python
rank_skills(task, context, skill_db) -> [(skill_id, score, rationale)]
```

`context` is a list of recent events in either of two formats:
```python
{"type": "state", "key": "shop_open", "value": True}          # direct state update
{"type": "ui", "element": "shop_button", "state": "clicked"}  # UI interaction
```

`skill_db` is a pre-loaded list of `SkillDefinition` objects. Loading is the
caller's responsibility - `rank_skills` is a pure function over the provided
library, making it straightforward to test in isolation.

### Two-Stage Retrieval

**Stage 1 - Recall (embedding similarity):**
Embed the task description. Sort the full skill library by cosine similarity
against each skill's `description` field. Return the `top_k=5` candidates.

- Handles vocabulary mismatch: "purchase" matches "buy", "open backpack"
  matches "open inventory".
- Fast: linear scan over the full library is acceptable at <200 skills.
  k=5 gives near-perfect recall at this scale; for >500 skills, k should
  scale as ~log(N).
- Does NOT guarantee skill applicability - similarity IS NOT feasibility.

**Stage 2 - Selection (precondition checking):**
Resolve current game state from the context event history. 
For each candidate, check preconditions against observed state and compute a final score:

```
score = clamp(similarity, 0) * (preconditions_met / total_preconditions)
```

If any hard-fail precondition is not met, `score = 0.0` and the skill is excluded from results - but its rationale is retained for diagnostics.

Rationale:
* **Why not pure embedding?** Similarity IS NOT applicability. 
"Buy item from shop" and "buy item from auction house" have near-identical embeddings but completely different preconditions.
* **Why not pure rule-matching?** Vocabulary mismatch - "purchase sword" won't keyword-match a `buy_item` skill without a semantic layer.

### Context Integration

Context feeds exclusively into Stage 2 for precondition resolution. 
Recent events are mapped to game state flags (`shop_button clicked` -> `shop_open: true`) which are then checked against each candidate's preconditions.

Context does not modify the embedding similarity score in Stage 1. 
Mixing context into the task embedding was considered and rejected: it would dilute the task signal with recent history noise without a principled weighting scheme.

### Debuggability

Every result includes a human-readable rationale string:
```
score=0.1480 sim=0.222 preconditions=2/3 | in_game=PASS | shop_open=FAIL(got True, want False) | any_menu_open=unknown(assumed-ok)
```

Hard-fail exclusions are also surfaced with rationale:
```
EXCLUDED sim=0.831 hard-fail | in_game=PASS | shop_open=HARD-FAIL(got False, want True)
```

**Unknown state keys** (not present in the resolved game state) are soft-passed with an `assumed-ok` note. 
This is a deliberate design choice: treating unknown state as failure would block most skills in early episodes before the agent has built up observed state. 
The assumption is explicit and visible in the rationale, not silent.

### Embeddings

The current implementation uses deterministic mock embeddings (seeded random unit vectors) so the prototype runs without an API key. 
The swap point is a single function in [`utils/vectors.py`](utils/vectors.py). 
In production:

```python
# Replace body of embed() in utils/vectors.py with:
import openai

# 1. Embed with OpenAI API (or any other embedding provider).
response = openai.embeddings.create(
    model="text-embedding-3-small",
    input=text,
    dimensions=embedding_dim,
)
embedding = np.array(response.data[0].embedding, dtype=float)

# 2. Normalise to unit vector.
normalised = embedding / np.linalg.norm(embedding)

# 3. Return the normalised vector.
return normalised
```

The scoring formula and all downstream logic are unchanged.

---

## Task 4: Skill Execution

### Replanning Triggers

The executor aborts a skill and replans when:

- A hard-fail precondition becomes false *during* execution (e.g., shop closes unexpectedly while `buy_item` is running).
- The postcondition is not satisfied within a configurable timeout (default 10s).
- An unrecognised UI state appears that no adapter selector matches.
- Max retries (`max_retries` on the skill) are exhausted without the postcondition being satisfied.

### Recovery Ladder

When a skill fails, recovery is attempted in order before escalating:

1. **Retry the last action** - handles transient UI lag.
2. **Skill-specific recovery** - run the `FailureMode.recovery` strategy for the matched failure pattern (e.g., `scroll_shop_inventory` then retry).
3. **`return_to_known_state`** - close all menus, verify `in_game: true` and  `any_menu_open: false`. Implemented per-game in the `GameAdapter`. Used when the agent's current UI position is ambiguous or unrecoverable without a clean slate.
4. **`abort`** - surface failure to the planner with the full rationale string. The planner selects the next-best skill from the original top-k results.

Hard-fail recoveries skip steps 1-2 and go directly to abort, since no retry
can overcome a categorically impossible precondition.

### Short-Term Memory

The `context` argument to `rank_skills` is a rolling buffer of the last N=10
`(frame, action, event)` tuples, implemented as a plain Python ring buffer.
This serves two purposes:

- **Precondition resolution** - recent events set game state flags used in Stage 2 of retrieval.
- **Loop detection** - if the same action appears 3+ consecutive times without a state change, this is treated as a replanning trigger.

No attention mechanism or embedding of the buffer is used. 
Context feeds into precondition resolution, not into the embedding similarity calculation (see Task 3 rationale). 
If richer context integration is needed, the `context` argument of [`rank_skills`](rank_skills.py) should be exploited.

---

## Task 5: Evaluation

Seven metrics that target real failure modes, ordered by diagnostic value:

**1. Skill transfer rate - Game B after learning in Game A**
Run the top-5 library skills in Game B with only a new `GameAdapter` (no `SkillDefinition` changes). 
Measure % that complete without human correction.
Target: >70%.
*Catches:* abstract skills with game-specific assumptions in preconditions.

**2. Retrieval precision@k**
Given a labelled set of `(task description, correct skill_id)` pairs, measure how often the correct skill appears in the top-k results.
Target: >85% precision@3.
*Catches:* embedding recall and synonym failures.

**3. Precondition false-positive rate**
Count how often a skill passes precondition checking but then fails at execution. 
A high rate means preconditions are too coarse.
Target: <15%.
*Catches:* skills where the abstract preconditions don't faithfully represent what the game actually requires.

**4. Time-to-complete and action efficiency**
Time and action count to complete a benchmark task (e.g., "buy potion and equip sword"). Compare against human performance.
*Catches:* skill chains with unnecessary intermediate steps or excessive retry
loops.

**5. Rationale coverage for logging and interpretability**
Assert that every `rank_skills` call returns a non-empty rationale string for each result. 
Automated check: `assert len(rationale) > 0` for all outputs.
*Catches:* silent scoring bugs where the rationale generation path is skipped.

**6. Regression of previously learned skills after library updates**
After adding new skills, re-run the benchmark suite. 
Log any skill whose success rate drops >10% - regression could be caused by a conflict introduced by a new skill.
*Catches:* skills that silently break when the library grows.

**7. Skill bloat/usage monitoring**
Monitor skill usage over time - skills that are used too often and skills that are seldom used are both potentially problematic.
*Catches:* skills that are never used and skills that are used too often.

**8. Skill success rate under UI perturbations**
Apply random offsets to UI element positions (e.g. +/-20px) and verify adapter selectors still locate targets.
Target: >90% pass rate.
*Catches:* over-fitted selectors that break on resolution changes or minor UI patches.
---

## What Was Not Built and Why

| Skipped | Why |
|---|---|
| Vector DB (Weaviate / FAISS / Chroma) | Overkill for <200 skills; linear scan + numpy is sufficient and eliminates infrastructure overhead |
| Graph DB | `requires` / `conflicts_with` YAML fields give 80% of graph traversal benefits with zero infra |
| Fine-tuned retrieval model | Embedding API + cosine similarity is sufficient; fine-tuning requires labelled data we don't have |
| RL-based skill evolution | Relevant (SkillRL pattern) but out of scope for MVP |
| Annotation-free skill boundary detection | Exercise provides pre-segmented demos; relevant for bootstrapping from raw gameplay footage in future |
