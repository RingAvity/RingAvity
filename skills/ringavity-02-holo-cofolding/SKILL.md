---
name: ringavity-02-holo-cofolding
description: Generate ternary holo enzyme-substrate-cofactor complexes with Boltz-2.2.1 inside the standardized RingAvity CUDA 12.4 runtime, ensuring required cofactors and ligands are co-folded together.
category: enzyme-engineering
---

# RingAvity Skill 02 · Ternary Holo Co-Folding (Boltz-2.2.1)

Use this skill after **Motif Guard** validates candidate variants and before docking or explicit-solvent MD.

## Protocol
1. **Never fold apo structures alone** for multi-substrate plant enzymes; always supply:
   - Chain A: validated mutated protein sequence from `motifGuard`
   - Chain B: target aromatic substrate SMILES (e.g. benzyl alcohol, coniferyl alcohol, cinnamyl alcohol)
   - Chain C: mandatory cofactor SMILES (e.g. `Acetyl-CoA`, `SAM`, or `NADPH`)
2. **Dispatch via standardized GPU runtime**:
   ```bash
   docker run --rm --gpus all -v "$WORKDIR:/work" \
     ghcr.io/ringavity/runtime:1.0.0-cu124 \
     ringavity-worker boltz --input /work/complex.yaml --out /work/boltz_out
   ```
3. **Quality gates**:
   - Inspect `pLDDT`, `ipTM`, and initial catalytic distances `d(His_NE2···Sub_O)` and `d(Sub_O···AcCoA_C)`.
   - Discard poses where cofactor binds outside the CoA tunnel or substrate is solvent-exposed (> 10 Å from catalytic base).
