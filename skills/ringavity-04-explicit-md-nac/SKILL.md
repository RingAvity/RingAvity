---
name: ringavity-04-explicit-md-nac
description: Run production-length explicit-solvent OpenMM 8.4 MD (ff14SB + OpenFF 2.2 + TIP3P + 4 fs HMR) and evaluate Near-Attack Conformation (NAC), Strict NAC, substrate retention, and GBn2 MM-GBSA.
category: enzyme-engineering
---

# RingAvity Skill 04 · Explicit-Solvent MD & NAC Scoring (OpenMM 8.4)

Use this skill to physically test whether a candidate mutant sustains catalytically productive geometry under realistic thermal and aqueous fluctuations.

## Force Field & Simulation Standard
- Protein: Amber `ff14SB`; Ligands & Cofactor: `OpenFF 2.2` (`Sage`, AM1-BCC / Nagl charges); Solvent: explicit `TIP3P` water box (`10 Å` padding, `0.15 M NaCl`).
- Integrator: LangevinMiddle (`300 K`, `4 fs` timestep with Hydrogen Mass Repartitioning `HMR`).
- Production duration: `15 ns` rapid triage (multi-candidate screen) and `40–100 ns` confirmation for top leads (`~64 ns/h` on RTX 4090).

## Primary Physical Metrics Written to SQLite
- **NAC %**: frames simultaneously satisfying `d(His_NE2···O_sub) <= 4.0 Å` and `d(O_sub···C_thioester) <= 4.5 Å`.
- **Strict NAC %**: tighter reactive window (`d(His···O) <= 3.5 Å`, `d(O···C) <= 3.8 Å`, Bürgi–Dunitz angle `90°–125°`).
- **Retention %**: fraction of frames with substrate COM within `8.0 Å` of catalytic center.
- **MM-GBSA (`dG_prod`)**: GBn2 implicit-solvent binding free energy averaged over equilibrated snapshots.
