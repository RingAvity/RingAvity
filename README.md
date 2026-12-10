<div align="center">

<h1>RingAvity</h1>

<p><strong>An Open-Source, Knowledge-Grounded Agent Platform for Discovering and Redesigning Plant Aromatic Biosynthetic Enzymes</strong></p>

<p>
  <a href="https://doi.org/10.5281/zenodo.24897747"><img src="https://img.shields.io/badge/Zenodo-10.5281%2Fzenodo.24897747-1D4E89?style=for-the-badge&logo=zenodo&logoColor=white" alt="Zenodo DOI"></a>
  <a href="https://ringavity.github.io/RingAvity-Benchmarks/"><img src="https://img.shields.io/badge/Benchmarks-Interactive%20Preview-2D6A4F?style=for-the-badge&logo=githubpages&logoColor=white" alt="Interactive Preview"></a>
  <a href="https://ringavity.org"><img src="https://img.shields.io/badge/Web%20Workbench-Live%20Demo-0F766E?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Live Demo"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-334155?style=for-the-badge" alt="MIT License"></a>
</p>

<p>
  <a href="#overview">Overview</a> &bull;
  <a href="#architecture">Architecture</a> &bull;
  <a href="#benchmark-highlights">Benchmarks</a> &bull;
  <a href="#repositories--data">Repositories & Data</a> &bull;
  <a href="#citation">Citation</a>
</p>

<img src="assets/Fig1_Platform_Workflow.png" alt="RingAvity Interactive Workbench" width="96%">

</div>

---

## Overview

Volatile benzenoids and phenylpropanoids drive floral fragrance and flavor quality across horticultural crops such as *Prunus mume*, *Jasminum sambac*, *Osmanthus fragrans*, *Camellia sinensis*, and orchids. Yet enzyme discovery and rational redesign remain fragmented across species-specific literature, metabolic repositories, co-folding models, docking engines, and molecular dynamics (MD) tools.

**RingAvity** unifies these layers inside an open-source, model-agnostic browser workbench and MCP-accessible agent (**RingAgent**):

- **Hybrid Reaction Knowledge Graph (M1)** — Indexes **59,772** plant aromatic articles (2000–2026), **889,983** vector chunks, **371,172** structured KG assertions, and **193,675** mapped reactions across PMN, Rhea, KEGG, BRENDA, UniProt, and PDB.
- **Catalytic-Core Lock & Tail Truncation (M2)** — Automatically freezes conserved catalytic and cofactor-binding residues while identifying disordered terminal tails (e.g., AtPAL1 &Delta;N33).
- **Cofactor-Aware Structure & Physics Funnel (M3–M6)** — Couples **Boltz-2.1** holo complex folding (protein + substrate + native cofactor), **GNINA 1.1** active-site 3D CNN docking, and **OpenMM 8** (AMBER14 / GBn2 / OpenFF 2.2.0) near-attack conformation (NAC) screening into a traceable archive.
- **Swappable LLM Backbone** — Decouples domain memory and physical validation from model scale, supporting lightweight open-weight models (e.g., 27B) as well as commercial OpenAI-compatible endpoints.

---

## Architecture

<div align="center">
  <img src="assets/Fig2_Architecture_and_KG_Retrieval.png" alt="RingAvity Architecture and Retrieval Ablation" width="96%">
</div>

| Module | Capability | Core Stack |
|---|---|---|
| **M1 · Hybrid KG** | Lexical (BM25) + dense vector + reaction-graph traversal with live Crossref DOI grounding | SQLite FTS5 · Dense Index · Reaction KG |
| **M2 · Core Lock** | Catalytic core & cofactor residue protection; automated disordered-tail detection | UniProt Annotations · 3D Pocket Rules |
| **M3 · Holo Folding** | Co-folding of protein, native substrate, and mandatory cofactors (NADPH, SAM, HEM, MIO, CoA, UDP-sugars) | Boltz-2.1 |
| **M4 · Pocket Docking** | Active-site 24 Å pocket box localization, minimization, redocking, and 3D CNN scoring | GNINA 1.1 |
| **M5 · Catalytic MD** | 300 K explicit-geometry near-attack conformation (NAC) trajectory sampling | OpenMM 8 · AMBER14 · OpenFF 2.2.0 |
| **M6 · Multi-Metric Rank** | Joint ranking across pLDDT, ligand ipTM, GNINA score, MD-NAC, and verified citations | Traceable JSON / ZIP Archive |

---

## Benchmark Highlights

All evaluations across **E1–E7** are independently archived in [`RingAvity-Benchmarks`](https://github.com/RingAvity/RingAvity-Benchmarks) and permanently deposited on Zenodo ([`10.5281/zenodo.24897747`](https://doi.org/10.5281/zenodo.24897747)).

| Benchmark | Scale | Key Verified Result |
|---|---|---|
| **E1 · Retrieval Ablation** | 100 stratified queries | Recall@5: **26.0%** (BM25) &rarr; **47.0%** (Hybrid) &rarr; **86.0%** overall / **100.0%** long-tail (MRR@5 = **0.793**) |
| **E2 · 12-System Stratified QA & DOI Audit** | 360 questions &times; 12 systems (4,320 evals) | **89.7%** grounded QA (Qwen4-Max), **99.1–100.0%** Crossref-valid DOIs, **79–117** valid 2025–2026 citations (**0** across all 7 standalone LLMs) |
| **E2 · Open-Weight Elevation** | 4 cross-scale paired backbones | **Qwen3.8-27B** rises from **0.0%** &rarr; **75.3%** grounded QA (**+75.3 pp**), beating all 7 standalone frontier LLMs at **&#36;0.15 / 440 tasks** (~1/78 cost of Claude Opus 5.5) |
| **E3 · Rational Redesign Feasibility** | 80 plant aromatic targets &times; 12 systems | **97.5–100.0%** five-axis feasibility with **0** catalytic-core violations (vs. **0.0–2.5%** for standalone LLMs & Vector-RAG) |
| **E4 · Paired Holo vs. Apo Folding** | 25 cofactor-dependent plant crystals | Median Boltz-2.1 ligand RMSD halved (**0.707 vs. 1.250 Å**, *P* = 0.00135); cofactor clashes eliminated (**0.0% vs. 32.0%**; GNINA **0.0% vs. 48.0%**) |
| **E5 · AtPAL1 Homotetramer MD** | 8 constructs &times; 3 &times; 150 ps (3.6 ns CUDA) | Rejects deceptive static decoy **A7** (GNINA &minus;8.05 &rarr; **0.9% NAC**); prioritizes **A6** (&Delta;N33-V268I/I469V/Q494N, pLDDT **0.951**, **31.6% NAC** vs. **0.0% WT**) |
| **E6 · ProteinGym v1.0 DMS** | 500 variants / 20 enzyme families (100% completion) | Active-site (&le;10 Å) GNINA surges **7.5&times;** (**&rho; = +0.350**, *P* = 0.00048); distal (&gt;10 Å) governed by core burial (**&rho; = &minus;0.303**, *P* &lt; 10<sup>&minus;9</sup>) |
| **E7 · CatPred Out-of-Distribution** | 102 unseen EC–substrate complexes (59 *K*<sub>m</sub>) | Zero-shot cross-family p*K*<sub>m</sub> Spearman **&rho; = +0.390** (*P* = 0.0022), Pearson ***r* = +0.388** (*P* = 0.0024) |

---

## Repositories & Data

| Resource | Link | Description |
|---|---|---|
| **Platform Repository** | [`RingAvity/RingAvity`](https://github.com/RingAvity/RingAvity) | Source code, MCP server, self-hosting deployment guide, and live demo portal |
| **Benchmark Suite** | [`RingAvity/RingAvity-Benchmarks`](https://github.com/RingAvity/RingAvity-Benchmarks) | Tables S1–S7 (Excel & CSV), audit logs, and verification artifacts |
| **Interactive Data Preview** | [`ringavity.github.io/RingAvity-Benchmarks`](https://ringavity.github.io/RingAvity-Benchmarks/) | Standalone academic HTML browser for all E1–E7 tables and summaries |
| **Zenodo Permanent Archive** | [`10.5281/zenodo.24897747`](https://doi.org/10.5281/zenodo.24897747) | Versioned snapshot including 24 sanitized LLM logs & 110 Boltz-2.1 3D complexes |
| **Community Web Instance** | [`ringavity.org`](https://ringavity.org) | Optional hosted preview workbench *(availability subject to institutional hosting)* |

> **Release Note:** Clean self-hostable Docker source packaging and database-rebuilding connectors (respecting upstream academic licenses for BRENDA, KEGG, and PMN/PlantCyc) are being finalized alongside manuscript peer review. All E1–E7 raw tables, logs, and 3D structural complexes are immediately available on Zenodo and `RingAvity-Benchmarks`.

---
---

## Quickstart (Self-Hosted Docker / Option A Open-Source Stack)

RingAvity ships as a decoupled, vendor-neutral open-source stack (**MIT License**) with a bundled **CC BY 4.0 / Public Domain Mini Demo Knowledge Base** (`data/demo/ringavity_demo.sqlite`, 3.8 MB) so you can run the full workbench locally in under 60 seconds:

```bash
git clone https://github.com/RingAvity/RingAvity.git
cd RingAvity
cp .env.example .env
docker compose up -d --build
# Open http://localhost:8783
```

To enable local **GNINA** docking and **OpenMM 8** 14 Å pocket-shell molecular dynamics on an NVIDIA GPU host:

```bash
# Set RINGAVITY_COMPUTE_ENABLED=true in .env, then:
docker compose --profile gpu up -d --build
```

### Repository Structure

```text
RingAvity/
├── apps/
│   ├── api/ringavity/        # FastAPI workbench, RingAgent, unified search, Boltz-2.1, GNINA & OpenMM 8 orchestration
│   └── web/                  # React / Mol* / RDKit.js web workbench (src + production SPA bundle)
├── backend/agent/            # RingAgent system prompt & domain skill specifications
├── workers/compute_worker/   # Pluggable NVIDIA GPU worker (GNINA + OpenMM 8, local Docker or remote HTTP)
├── packages/contracts/       # SHA-256 sealed docking job & result JSON schemas
├── scripts/                  # Public data ingestion (Rhea/ChEBI/PlantCyc/KEGG) & scientific smoke tests
├── data/demo/                # Bundled CC BY 4.0 / Public Domain Mini Demo SQLite KB (128 enzymes, 2,018 Rhea reactions)
├── docs/SELF_HOSTING.md      # Full self-hosting, GPU worker, S3/MinIO, and full-KB rebuild guide
├── DATA_LICENSES.md          # Upstream scientific database license matrix & attributions
├── docker-compose.yml        # Zero-config SQLite + optional GPU / PostgreSQL / MinIO S3 profiles
├── Dockerfile                # Unified API + Web container
└── LICENSE                   # MIT License
```

See [docs/SELF_HOSTING.md](docs/SELF_HOSTING.md) and [DATA_LICENSES.md](DATA_LICENSES.md) for deployment details, optional S3/PostgreSQL profiles, and instructions to rebuild the full-scale knowledge graph from authorized upstream releases.

## Citation

If you use RingAvity, its benchmark datasets, or its cofactor-aware screening protocol in your research, please cite:

```bibtex
@dataset{wu_xu_zhao_2026_ringavity,
  author       = {Wu, Yaqi and Xu, Yuan and Zhao, Kai},
  title        = {RingAvity: An Open-Source Knowledge-Grounded Agent Platform for Plant Aromatic Biosynthetic Enzyme Discovery and Redesign},
  year         = {2026},
  publisher    = {Zenodo},
  doi          = {10.5281/zenodo.24897747},
  url          = {https://doi.org/10.5281/zenodo.24897747}
}
```

**Maintainers:** Yaqi Wu\* ([ORCID: 0009-0002-4357-1324](https://orcid.org/0009-0002-4357-1324)), Yuan Xu\* ([ORCID: 0009-0007-7651-4226](https://orcid.org/0009-0007-7651-4226)) (\*equal contribution / co-first authors) & Prof. Kai Zhao ([ORCID: 0000-0003-0468-2128](https://orcid.org/0000-0003-0468-2128)), Fujian Normal University.
