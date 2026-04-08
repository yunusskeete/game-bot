# Research Notes

Key findings from reviewing the literature before building.

## Relevant Prior Work

**Voyager (MineDojo/Voyager)**
- Best reference for skill library pattern in games
- Stores skills as executable JS code + natural language description
- Retrieval: embed description, cosine similarity, top-5
- Weakness: code-as-skill is game-runtime-specific; doesn't cross game boundaries
- Key lesson: embedding recall works; it's not sufficient alone

**Cradle (BAAI-Agents/Cradle)**
- Generalises to multiple games (RDR2, Stardew Valley, Cities: Skylines)
- Uses screenshots + keyboard/mouse as universal interface
- Has explicit "skill curation" module — most relevant to our Task 2
- Key lesson: game-agnostic interface layer is what enables multi-game transfer

**SkillRL (aiming-lab/SkillRL)**
- Abstracts successful trajectories into hierarchical skill bank
- General Skills (universal) vs Task-Specific Skills (category-level)
- Recursive evolution: rewrites skills based on validation failures
- Key lesson: skill update is harder than skill creation; plan for it

**SkillDiscovery / SBD (CraftJarvis)**
- Annotation-free skill boundary detection from raw video
- Uses prediction error spikes from unconditional policy as boundary signal
- NOT needed here — exercise provides pre-segmented demos
- Relevant for future: bootstrapping from YouTube gameplay footage

## Key Design Insights

### Skills should NOT be stored as code
Code-as-skill (Voyager) assumes a fixed runtime and action space.
Cross-game reuse requires separating INTENT (abstract, stable) from 
IMPLEMENTATION (game-specific adapter).

### Retrieval needs two stages
Embedding similarity alone fails because similarity ≠ applicability.
"Buy item from shop" and "buy item from auction house" have near-identical 
embeddings but incompatible preconditions.
Solution: embed for recall, check preconditions for selection.

### The graph is implicit in the metadata
You don't need a graph database. `requires: [open_inventory]` fields on 
each skill give you most of graph traversal benefits with zero infra.

### Structured metadata fields to get right early
These are hard to retrofit and critical for retrieval quality:
- preconditions (dict of game_state_key: expected_value)
- postconditions (dict of game_state_key: expected_value)  
- requires (list of skill_ids that must run first)
- conflicts_with (list of skill_ids that block this one)
- tags (list of semantic categories)
- game_coverage (list of games where this has been validated)

### Failure notes > deletion
Never delete a failing skill. Attach failure notes with context.
A skill with known failure modes is more useful than a missing skill.

## What Production Companies Do
Nobody discloses production skill retrieval architecture — it's core IP.
Closest to published production pattern: TITAN (MMORPG agent) uses staged 
selection: filter infeasible actions first, then heuristic + LLM ranking.
That's the pattern to follow.
