---
name: ringavity-03-active-site-docking
description: Perform active-site constrained docking and 3D-CNN rescoring with GNINA 1.1 to triage alternative substrate orientations and eliminate steric clashes prior to explicit-solvent MD.
category: enzyme-engineering
---

# RingAvity Skill 03 · Active-Site Docking & Pose Triage (GNINA 1.1)

Use this skill to compare alternative alcohol/phenylpropanoid orientations or cross-check non-native competing substrates in a fixed or co-folded holo pocket.

## Protocol
1. Center the docking box (`18 × 18 × 18 Å`) around the midpoint of the conserved catalytic histidine (`HXXXD`) and the cofactor reactive center (thioester carbonyl carbon of Acetyl-CoA).
2. Run GNINA 1.1 inside `ghcr.io/ringavity/runtime:1.0.0-cu124`:
   ```bash
   ringavity-worker dock --receptor holo_enzyme.pdb --ligand substrate.sdf --exhaustiveness 16
   ```
3. **Do NOT rank final mutants by docking score alone**: use GNINA (`CNNscore` + `CNNaffinity`) strictly as a fast steric filter (< 10 s/variant) before advancing top poses into explicit-solvent OpenMM MD.
