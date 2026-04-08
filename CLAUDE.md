# CLAUDE.md

## Project
Build a Skill Library system for a cross-game progression bot. 
Deliverables: Technical Design Document (PDF/Word) + Python code artifact. 
Timebox: 3-4 hours of real work.

## Deliverables
1. A design document covering Tasks 1-5 from EXERCISE.md
2. A Python module implementing Task 3: `rank_skills(task, context, skill_db)`
3. Supporting skill schema and example skill definitions (YAML)

## Guiding Principles
- **Practicality over completeness.** This is a small team. No graph DBs, no vector stores, no fine-tuning. Use stdlib + numpy + a single LLM API call where justified.
- **Separation of concerns.** Abstract skill intent must be separate from game-specific grounding. This is the key to cross-game reuse.
- **Debuggability.** Every retrieval decision must produce a human-readable rationale string. Silent scoring is not acceptable.
- **Explicit trade-offs.** For every design choice, note what you chose NOT to do and why. This matters as much as what you built.

## What NOT to build
- No vector database (ChromaDB, Pinecone, FAISS) — too much infra for MVP
- No graph database — represent skill relationships as YAML fields instead
- No fine-tuned models — use embedding API + cosine similarity at most
- No game environment simulation — mock it cleanly

## Code Standards
- Type-annotated Python (3.10+)
- Dataclasses or Pydantic for schemas
- Each function has a docstring explaining *why*, not just *what*
- Keep rank_skills.py under ~250 lines — complexity is a failure mode here

## Key Architecture Decisions (see docs/ARCHITECTURE.md for rationale)
- Skills stored as structured YAML with explicit preconditions/postconditions
- Retrieval: embedding similarity for recall → precondition check for selection
- Skill updates: staged promotion (candidate → validated → library)
- Game-specific adapters are separate from abstract skill definitions
