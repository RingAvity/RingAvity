# RingAvity

**An open-source, knowledge-grounded agent platform for plant benzenoid enzyme discovery and rational redesign.**

- **Live Community Demo Instance (optional hosted server):** https://ringavity.org
- **Benchmark Suite & Interactive Results Preview:** https://ringavity.github.io/RingAvity-Benchmarks/
- **Permanent Benchmark Archive (Zenodo DOI):** https://doi.org/10.5281/zenodo.24897747
- **Benchmarks Repository:** https://github.com/RingAvity/RingAvity-Benchmarks

## Overview
RingAvity integrates a curated plant benzenoid/phenylpropanoid reaction knowledge graph (59,772 articles, 371,172 structured enzyme–reaction assertions, and 193,675 reactions) with a decoupled agentic workflow (`RingAgent`) and multi-tier structural modeling (Boltz-2.1 holo co-folding, GNINA active-site minimization/redocking, and OpenMM 8 CUDA molecular dynamics near-attack conformation analysis).

## Key Verified Capabilities (E1–E7)
- **Model-Agnostic Knowledge Grounding (E1–E3):** Across four cross-scale paired LLM backbones (`Qwen3.8-27B`, `Qwen4-Max`, `GPT-6.2-Sol`, `GPT-6.2-Astra`), RingAvity elevates Grounded QA by +58.7 to +78.3 percentage points (reaching 89.7% overall and up to 93.3% on long-tail plant enzymes), achieves 99.1–100.0% Crossref-verified DOI validity (79–117 valid 2025–2026 citations vs. 0 across all seven standalone LLMs), and delivers 97.5–100.0% 5-axis design feasibility across 80 plant aromatic enzyme targets with zero catalytic-core violations.
- **Cofactor-Aware Holo Structural Fidelity (E4):** Across 25 cofactor-dependent plant crystal enzymes, co-folded holo modeling halves median ligand RMSD (0.707 A vs. 1.250 A, Wilcoxon *p* = 0.00135) and eliminates cofactor steric clashes (0.0% vs. 32.0% for Boltz-2.1; 0.0% vs. 48.0% for GNINA).
- **Tiered Structural Triage & Mechanistic MD-NAC (E5–E7):** Validated across 500 ProteinGym v1.0 enzyme mutants (20 families), 102 out-of-distribution CatPred enzyme–substrate complexes (*pKm* rho = +0.390, *p* = 0.0022), and 3.6 ns homotetramer OpenMM 8 CUDA MD on AtPAL1 variants (ranking candidate A6 first at 31.6% NAC while rejecting static-docking negative decoy A7 at 0.89% NAC).

## Self-Hosting & Reproducibility
RingAvity is designed for permanent, self-hostable deployment using standard FastAPI + React containers and pluggable OpenAI-compatible LLM endpoints (supporting both cloud frontier models and local/low-cost open-weight backbones such as 27B models). All benchmark tables, sanitized logs, and representative structural complexes are permanently archived on Zenodo (`10.5281/zenodo.24897747`).

## Authors & Citation
- **Yuan Xu** — College of Computer and Cyber Security, Fujian Normal University ([ORCID: 0009-0007-7651-4226](https://orcid.org/0009-0007-7651-4226))
- **Kai Zhao*** — College of Life Sciences, Fujian Normal University ([ORCID: 0000-0003-0468-2128](https://orcid.org/0000-0003-0468-2128))

```bibtex
@dataset{xu_zhao_2026_ringavity_benchmarks,
  author    = {Xu, Yuan and Zhao, Kai},
  title     = {RingAvity Benchmark Archive and Supplementary Data (E1-E7)},
  year      = {2026},
  publisher = {Zenodo},
  version   = {v1.0.0},
  doi       = {10.5281/zenodo.24897747}
}
```

## License
MIT License.
