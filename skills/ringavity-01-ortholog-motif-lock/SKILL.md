---
name: ringavity-01-ortholog-motif-lock
description: Audit wild-type plant aromatic enzyme sequences against verified orthologs, verify full-length N/C-terminal integrity, and lock conserved catalytic motifs (e.g. BAHD HXXXD and DFGWG) in SQLite before any mutagenesis.
category: enzyme-engineering
---

# RingAvity Skill 01 · Ortholog Audit & Conserved Motif Lock

Use this skill at **Round 0** of any plant aromatic enzyme engineering campaign (BAHD acyltransferases, OMTs, PIP reductases, PAL/CYP450s).

## Mandatory Pre-Mutagenesis Checklist
1. **Normalize & verify 1-based wild-type sequence** from FASTA or GenBank; reject ambiguous residues (`X`, `*`) or truncated cDNA clones missing conserved N-terminal lid helices or C-terminal clamps.
2. **Query the plant aromatic enzyme knowledge base** (`ringavity.searchKnowledge` / MCP `search_plant_enzymes`) to collect verified orthologs, EC reaction stoichiometry, and DOI provenance.
3. **Lock catalytic & structural motifs deterministically**:
   - BAHD acyltransferases: lock general-base `HXXXD` catalytic dyad (e.g. `JsBEAT1` `H161-D165`, `PhCFAT` `H155-D159`, `DBAT` `H162-D166`) and C-terminal `[DENQ]FGWG` fold clamp.
   - O-methyltransferases: lock Rossmann-fold SAM-binding motif and catalytic His/Glu dyad.
   - PIP reductases: lock `GXXGXXG` NADPH-binding core and catalytic Lys.
4. **Lock mandatory cofactors** (`Acetyl-CoA`, `SAM`, `NADPH`, `Heme`) so downstream folding and MD never omit catalytic cofactors.
5. **Commit Round 0 state to local SQLite** (`ringavity_projects.db`) before spawning Round 1.
