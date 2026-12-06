<div align="center">

# RingAvity

**Evidence-Grounded AI Platform for Plant Aromatic Metabolism and Structure-Guided Enzyme Engineering**

[![Live Server](https://img.shields.io/badge/Web%20Platform-ringavity.org-0f766e?style=for-the-badge)](https://ringavity.org)
[![MCP](https://img.shields.io/badge/MCP-Server%20Ready-1d4ed8?style=for-the-badge)](#model-context-protocol-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-475569?style=for-the-badge)](LICENSE)

</div>

## Overview

**RingAvity** is an open scientific workbench that couples a curated plant benzenoid and phenylpropanoid literature knowledge graph (**59,772** curated articles, **889,983** semantic vectors, **371,172** structured assertions, and **193,675** PMN/Rhea reaction entries) with deterministic UniProt sequence-indexed mutagenesis guardrails and a three-stage holo-state physical modeling funnel (**Boltz-2.1** cofactor-bound folding -> **GNINA** holo active-site docking -> **OpenMM 8** GPU Near-Attack Conformation molecular dynamics).

- **Live Web Platform**: https://ringavity.org
- **Dry-Lab Benchmarks & Reproducibility Suite**: https://github.com/RingAvity/RingAvity-Benchmarks

## Architecture

1. **M1 · Domain Knowledge Graph & Provenance Engine**: Hybrid BM25 + dense vector + Neo4j/Rhea reaction-graph retrieval with strict DOI provenance enforcement.
2. **M2 · Deterministic Sequence- & Cofactor-Constrained Mutagenesis**: Exact wild-type residue verification, catalytic-core freezing, mandatory cofactor locking, and second-shell pocket hotspot selection.
3. **M3 · Three-Stage Holo Physics Funnel**: Cofactor-aware holo complex prediction (Boltz-2.1), active-site pocket docking (GNINA), and catalytic Near-Attack Conformation molecular dynamics (OpenMM 8 CUDA).

## Model Context Protocol (MCP)

RingAvity exposes verified literature KG search, reaction-cofactor lookup, and enzyme design tools over MCP so external AI assistants can query evidence-grounded plant enzymology directly. Configuration and client setup instructions will be synced with the v1.0.0 release.

## Citation

Manuscript in preparation (*Horticultural Plant Journal*). Citation metadata and Zenodo archive DOI will be linked here upon release.

## License

Released under the [MIT License](LICENSE).
