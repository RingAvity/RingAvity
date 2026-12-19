---
name: ringavity-06-selectivity-xtb-audit
description: Evaluate competing-substrate selectivity, estimate transition-state activation barriers with GFN2-xTB 6.8.0 on MD-sampled cluster snapshots, and export SnapGene (.gb) and portable .ringavity.zip deliverables.
category: enzyme-engineering
---

# RingAvity Skill 06 · Selectivity, GFN2-xTB Barrier Audit & Wet-Lab Handoff

Use this skill in the final round before wet-lab gene synthesis or site-directed mutagenesis.

## Protocol
1. **Substrate selectivity audit**: Compare target substrate vs key physiological competing substrates (e.g. benzyl vs coniferyl/cinnamyl alcohol) under identical MD settings.
2. **QM cluster barrier scan (GFN2-xTB 6.8.0)**:
   - Extract `5` representative NAC snapshots from equilibrated explicit MD.
   - Carve active-site cluster (catalytic dyad + substrate + acetyl-thioester fragment + key mutated pocket sidechains) and run constrained reaction-coordinate scans (`d(O···C)`) in `ghcr.io/ringavity/runtime:1.0.0-cu124`:
     ```bash
     ringavity-worker xtb --variant JsBEAT1_Lead1 --ts-scan --snaps 5
     ```
3. **Traceable wet-lab handoff**:
   - Export ranked metrics CSV (`*_campaign_ranking.csv`), codon-optimized SnapGene GenBank file (`*.gb`) annotated with locked catalytic cores and engineered mutation codons, and portable `.ringavity.zip` archive from SQLite.
