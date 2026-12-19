---
name: ringavity-05-isolated-round-triage
description: Orchestrate multi-round enzyme redesign by reading compact SQLite metrics into fresh round context, validating every proposed mutant with deterministic Motif Guard, and logging physical failure reflections.
category: enzyme-engineering
---

# RingAvity Skill 05 · Multi-Round Isolated Redesign & Motif Guard

Use this skill to eliminate long-context hallucination and residue-index drift across 3–6 iterative redesign rounds.

## Core Discipline
1. **Fresh round context**: At the start of round `N`, inject ONLY the compact SQLite ranking table (`WT`, locked motifs, top variants, and physical failure modes from round `N-1`) — never drag raw multi-turn chat logs across rounds.
2. **Deterministic pre-dispatch guard**: Pass every proposed mutation set through `ringavity.validateMutations` (`motifGuard.ts`) BEFORE generating any structure or MD script.
   - Any violation (`WT_RESIDUE_MISMATCH`, `LOCKED_MOTIF_VIOLATION`, `DUPLICATE_POSITION`, `MISSING_COFACTOR`) must be repaired using the structured remediation message.
3. **Conservative mutation budget**: Propose `1–3` focused second-shell pocket substitutions per round; avoid simultaneous 5+ site leaps that collapse fold stability.
4. **Negative-control sanity check**: Maintain WT baseline and verify that mutations improving NAC do not inflate backbone RMSD (`> 2.5 Å`) or expel the cofactor.
