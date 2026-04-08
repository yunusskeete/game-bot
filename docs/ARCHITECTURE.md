# Architecture Decisions

## Core Abstraction: Skill vs Adapter

A skill has TWO layers:

**Abstract skill** (game-agnostic, lives in the library):
- Intent, preconditions, postconditions, failure modes
- This is what gets retrieved and reasoned about

**Game adapter** (game-specific, keyed by skill_id + game_id):
- Concrete action sequences, UI element selectors, keybinds
- This is what gets executed

This separation is why reuse is possible. "Open inventory" as an abstract 
skill has stable preconditions and postconditions across games. Only the 
adapter changes (press I vs tap icon vs press Start).

## Skill Retrieval: Two-Stage

**Stage 1 - Recall (embedding similarity):**
Embed task description. Compute cosine similarity against all skill
description embeddings. Return top-k candidates (k=5).
- Fast, handles synonyms ("purchase" ↔ "buy")
- Does NOT guarantee applicability
- k=5 is a heuristic; with <200 skills recall at k=5 is near-perfect.
  If the library grows beyond ~500 skills, k should scale as ~log(N).

**Stage 2 - Selection (precondition checking):**
For each candidate, check preconditions against current observed game state.
Produce rationale string explaining which preconditions passed/failed.

Scoring formula:
```
base_score        = cosine_similarity(task_embedding, skill_embedding)
precondition_ratio = met_preconditions / total_preconditions

# Hard-fail: any FailureMode.is_hard_fail precondition not met zeroes the score
if any hard-fail precondition is not met:
    final_score = 0.0
else:
    final_score = base_score * precondition_ratio
```

A skill with high embedding similarity but a failed hard-fail precondition
scores 0 and will not appear in top-k. This is intentional: a lower-
similarity applicable skill is always preferred over a higher-similarity
inapplicable one.

**Context integration:**
Recent event history (last N events) is used exclusively for **precondition
resolution** - events are mapped to game state flags that are checked against
each candidate skill's preconditions. Context does NOT modify the embedding
similarity score. This is deliberate: mixing context into the embedding
introduces noise without a principled weighting scheme. Concretely: a recent
`{"type": "ui", "element": "shop_button", "state": "clicked"}` event sets
`shop_open: true`, which allows `buy_item` to pass its hard-fail precondition.

Rationale:
* Why not pure embedding? Similarity is not applicability. "Buy item from shop" and "buy item from auction house" have near-identical embeddings but completely different preconditions.
* Why not pure rule/graph matching? Vocabulary mismatch - "purchase sword" won't keyword-match "buy_item" skill without semantic layer.

## Skill Discovery from Demonstrations

Given demonstration trajectories (frame, action, event) from EXERCISE.md:

1. **Segment by UI events** - `{"type": "ui", "element": X, "state": "clicked"}`
   events are natural skill boundaries. A new UI element type = new skill candidate.
2. **Extract preconditions** - what game state is true at segment start?
3. **Extract postconditions** - what changed by segment end?
4. **Propose via LLM** - send segment summary to LLM, ask it to name the skill
   and formalise pre/postconditions.
5. **Deduplicate** - embed the proposed skill description and compare against
   existing library entries. If cosine similarity > 0.92 with an existing skill,
   merge rather than add. This prevents synonym explosion (`buy_health_potion`
   vs `purchase_potion`). The 0.92 threshold is conservative to avoid false
   merges; tunable once we have more library entries.
6. **Validate** - replay in same environment, require N=3 successes before
   promoting to VALIDATED. (NOTE: N=3 is a heuristic; the real requirement is
   diversity of starting conditions, not raw count.)
7. **Cycle check** - before writing to the library, verify that the new
   skill's `requires` graph contains no cycles (DFS visited-set, 3 lines).
   Cycles are rejected at write time. Silent cycles cause unbounded planner
   recursion.

## Skill Lifecycle
demo/exploration -> CANDIDATE (unvalidated)
-> VALIDATED (N successes in Game A)
-> LIBRARY (used in ≥1 other game)
-> DEPRECATED (success rate < threshold)

Failure notes are ATTACHED to skills, never cause deletion.
A skill with failure notes is more useful than a missing skill.

## Skill Execution (Task 4)

**Replanning triggers - when to abort a skill mid-execution:**
- A hard-fail precondition becomes false during execution (e.g., shop closes
  unexpectedly while `buy_item` is running)
- Termination condition not met within a timeout (configurable per skill,
  default 10s)
- An unrecognised UI state appears that no adapter selector matches
- Max retries exhausted without postcondition being satisfied

**Recovery ladder (ordered - try each before escalating):**
1. Retry the last action (transient UI lag)
2. Run the skill-specific recovery from the matched `FailureMode`
3. `return_to_known_state` - close all menus, verify `in_game: true` and
   `any_menu_open: false`. Implemented per-game in the `GameAdapter`.
   Used when the agent's UI state is ambiguous.
4. `abort` - surface failure to the planner with full rationale string.
   Planner selects the next best skill from the original top-k list.

**Short-term memory - without over-engineering:**
A simple rolling buffer of the last N=10 (frame, action, event) tuples,
stored in a plain Python ring buffer. This is the `context` argument to
`rank_skills`. It serves two purposes:
- Precondition resolution: recent events set game state flags
- Loop detection: if the same action appears 3+ times consecutively
  without a state change, treat it as a replanning trigger

No attention mechanism, no embedding of the buffer. If richer context
integration is needed later, the `context` argument to `rank_skills` is
already the extension point.

---

## Evaluation (Task 5)

Five metrics that catch real failure modes, ordered by diagnostic value:

**1. Skill success rate under UI perturbations**
Apply random offsets to UI element positions (±20px) and test whether
the adapter's selectors still locate the target. Pass threshold: >90%.
Catches: over-fitted selectors that break on resolution changes or
UI patches.

**2. Skill transfer rate: Game B after training on Game A**
Run the top-5 library skills in Game B with only a new `GameAdapter`
(no SkillDefinition changes). Measure % that complete without human
correction. Target: >70%. Catches: abstract skills that smuggled
game-specific assumptions into preconditions.

**3. Retrieval precision@k**
Given a set of (task description, correct skill) pairs, measure how
often the correct skill appears in the top-k retrieval results.
Catches: embedding recall failures and synonym gaps. Target: >85%
precision@3.

**4. Precondition false-positive rate**
Count how often a skill passes precondition checking but then fails
at execution. A high rate means preconditions are too loose - the
selection stage is not filtering well enough. Target: <15%.

**5. Time-to-complete and action efficiency**
Wall-clock time and action count to complete a benchmark task (e.g.,
"buy potion and equip sword"). Compare against the reactive baseline
policy from the exercise brief. Catches: skill chains with unnecessary
intermediate steps or excessive retry loops.

**6. Regression: previously learned skills after library updates**
After adding new skills, re-run the full benchmark suite for all
LIBRARY-status skills. Any skill whose success rate drops >10% flags
a regression - either a conflict introduced by a new skill or a broken
`requires` chain. This is the system-level catastrophic forgetting check.

**7. Rationale coverage**
Every retrieval call must produce a non-empty rationale string for each
returned skill. Automated check: assert `len(rationale) > 0` for all
`rank_skills` outputs. Catches: silent scoring bugs where the rationale
generation path is skipped.

---

## What We Deliberately Did Not Build

| Skipped | Why |
|---|---|
| Vector DB (FAISS/Chroma) | Overkill for <200 skills; dict + numpy is fine |
| Formal graph structure | YAML `requires` fields give 80% of the benefit |
| Fine-tuned retrieval model | Embedding API + cosine similarity is sufficient |
| SBD-style video segmentation | Pre-segmented demos are provided; future work |
| RL-based skill evolution | SkillRL pattern - relevant but out of scope for MVP |
