<div align="center">
  <a href="https://ringavity.org"><img src="assets/ringavity-logo.png" width="76" alt="RingAvity Logo"></a>
  <h1>RingAvity</h1>
  <p><strong>Self-Verifying Agent Harness &amp; Structural Workbench for Plant Benzenoid/Phenylpropanoid Enzyme Discovery and Rational Design</strong></p>
  <p><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a></p>
  <p>
    <a href="https://github.com/RingAvity/RingAvity/releases"><img alt="Release" src="https://img.shields.io/github/v/release/RingAvity/RingAvity?label=release&amp;logo=github&amp;color=6346c5"></a>
    <a href="LICENSE"><img alt="License: MIT / Apache-2.0" src="https://img.shields.io/badge/license-MIT_%7C_Apache--2.0-478569"></a>
    <a href="https://ringavity.org/download"><img alt="Desktop Clients" src="https://img.shields.io/badge/desktop-Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-596476"></a>
    <a href="https://ringavity.org/skills"><img alt="MCP &amp; Skills" src="https://img.shields.io/badge/MCP%20%26%20Skills-ready-6a55bd"></a>
    <a href="https://doi.org/10.5281/zenodo.24897747"><img alt="Zenodo Archive" src="https://img.shields.io/badge/Zenodo-10.5281%2Fzenodo.24897747-1D4E89"></a><br>
    <img alt="React 19" src="https://img.shields.io/badge/React-19-087ea4?logo=react&amp;logoColor=white">
    <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&amp;logoColor=white">
    <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&amp;logoColor=white">
    <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&amp;logoColor=white">
    <img alt="Electron" src="https://img.shields.io/badge/Electron-47848F?logo=electron&amp;logoColor=white">
    <img alt="CUDA 12.4 Runtime" src="https://img.shields.io/badge/CUDA%2012.4-Boltz%20%C2%B7%20GNINA%20%C2%B7%20OpenMM%20%C2%B7%20xTB-76B900?logo=nvidia&amp;logoColor=white">
  </p>
  <p>
    <a href="https://ringavity.org/workspace"><img src="assets/workbench/buttons/en-workspace.svg" height="38" alt="Open Workbench"></a>
    <a href="https://ringavity.org/download"><img src="assets/workbench/buttons/en-download.svg" height="38" alt="Desktop Client"></a>
    <a href="https://ringavity.org/skills"><img src="assets/workbench/buttons/en-skills.svg" height="38" alt="Skills &amp; MCP"></a>
    <a href="https://ringavity.org/runtime"><img src="assets/workbench/buttons/en-runtime.svg" height="38" alt="Compute Node"></a>
  </p>
</div>

[![RingAvity Agentic Workbench Overview](assets/workbench/en-home.png)](https://ringavity.org/)

---

## ✨ Overview & Capabilities

**RingAvity** is an open-source agentic harness platform and interactive structural workbench tailored for horticultural floral-scent and phenylpropanoid/benzenoid biocatalyst engineering. It couples model-agnostic LLM orchestration with verifiable plant enzymology, deterministic active-site verification, and containerized physics execution:

- **📚 Plant Enzymology MCP Knowledge Base** — Integrates **59,772 articles** (2000–2026), **889,983 passages**, **371,172 assertions**, and **185,679 canonical reactions** aligned across UniProt, RCSB PDB, PMN, Rhea, BRENDA, and PubChem, plus live PubMed / Europe PMC lookup via standard MCP endpoints.
- **🧭 Mixed-Initiative Research Canvas** — Unifies natural-language **RingAgent** reasoning with aggregated search, pathway-to-enzyme selection, interactive 3D structure visualization, residue tagging, and MD trajectory playback in one shared workspace.
- **🖥️ Cross-Platform Desktop Harness** — Native Windows, macOS, and Linux client keeping projects, sequences, and multi-round design states locally with native file I/O, Python/Node/shell tool execution, and custom or local LLM API support.
- **⚡ Tiered Biophysical Verification Runtime** — Connects seconds-scale cofactor-aware **Boltz-2.2.1** co-folding and **GNINA 1.1** pocket docking seamlessly to containerized **OpenMM 8.4** explicit TIP3P dynamics and **GFN2-xTB** barrier scans on user-attached GPU nodes.

---

## 🔬 Research Workflows

### 📚 Evidence-Grounded Literature & Unified Search

Open **[Literature & Search](https://ringavity.org/workspace?view=research&tab=papers)** to query `Jasminum sambac` or any target metabolite/enzyme across both the indexed corpus and live PubMed / Europe PMC records. Cite verified papers directly onto the shared research canvas so RingAgent preserves DOI provenance across multi-round redesign.

[![Literature Search with Live Paper Links](assets/workbench/en-papers.png)](https://ringavity.org/workspace?view=research&tab=papers)

### 🧬 Pathway-to-Enzyme Selection & Interactive 3D Inspection

Search `benzyl alcohol` in the **[Catalog](https://ringavity.org/catalog)**, trace biosynthetic reactions via **Set target → See pathways**, and select candidate enzymes directly from reaction steps. Load experimental PDB or AlphaFold models in the 3D viewer, inspect pocket residues by index, and hand active selections straight back to RingAgent to explore mutation strategies.

[![Pathway-to-Enzyme Selection](assets/workbench/en-route.png)](https://ringavity.org/catalog)

[![Interactive 3D Structure & Residue Selection](assets/workbench/en-structure.png)](https://ringavity.org/catalog)

### 🤖 Quick Entry Points by Input Type

| Input Asset | Recommended Workflow |
| :--- | :--- |
| 🧪 **Compound / Metabolite** | Search e.g. `benzyl alcohol`, inspect reaction topologies in **Pathways**, and select candidate BAHD/OMT/PAL enzymes in place. |
| 🧬 **FASTA Sequence** | Drop custom sequences into **Sequence**; deterministic Motif Guard locks catalytic cores (`HXXXD` / `DFGWG`) before any round submission. |
| 📈 **MD Trajectory** | Open **[Dynamics](https://ringavity.org/workspace?view=research&tab=dynamics)** to play multi-model PDBs or pair `.dcd` / `.xtc` explicit trajectories with frame-by-frame structural scrubbing. |

---

## 📊 Benchmarks & Validation

Full reproducible evaluation tables and interactive visualizers are hosted at **[RingAvity Benchmarks](https://ringavity.github.io/RingAvity-Benchmarks/)** and **[`RingAvity-Benchmarks`](https://github.com/RingAvity/RingAvity-Benchmarks)**.

| Evaluation Axis | Benchmark Scope | Measured Performance |
| :--- | :--- | :--- |
| **📖 Grounded Enzyme QA** | 12 systems across 360 stratified items | **89.7%** blind-judge accuracy (27B model surpasses all 7 standalone LLMs on grounded QA) |
| **🔎 Long-Tail Retrieval** | 100 stratified plant enzyme queries | **100.0%** Recall@5 (`33/33`) on long-tail low-resource enzymes |
| **🛡️ Single-Pass Design Audit** | 80 targets across 5 hard axes (`960` audits) | **97.5%–100.0%** overall feasibility · **0** catalytic-core violations |
| **🔄 Multi-Round Workflow Ablation** | 12 multi-round engineering campaigns | **91.7%** task completion · **0.0%** residue/context drift |
| **⚗️ Explicit TIP3P Validation** | *J. sambac* `JsBEAT1` + cross-species BAHD controls | **6.8×** strict NAC gain (15 ns measured) · `PhCFAT` **3/3** & `DBAT R363H` **29.7×** retention |

---

## 🖥️ Desktop Harness, Skills/MCP & GPU Compute Node

### 📦 Desktop Client

**[Download Desktop Harness](https://ringavity.org/download)** — Local project storage, multi-round SQLite tracking, native file/document I/O, local code/shell execution, and custom/local LLM endpoints:

- [Windows x64](https://ringavity.org/api/v1/downloads/RingAvity-win32-x64.zip) &nbsp;·&nbsp; [macOS Apple silicon](https://ringavity.org/api/v1/downloads/RingAvity-darwin-arm64.zip) &nbsp;·&nbsp; [Linux x64](https://ringavity.org/api/v1/downloads/RingAvity-linux-x64.tar.gz) &nbsp;·&nbsp; [GitHub Releases (v1.0.0)](https://github.com/RingAvity/RingAvity/releases/tag/v1.0.0)

### 🧩 Attach RingAvity Skills & MCP to External Agents

Browse **[Skills & MCP](https://ringavity.org/skills)** or paste the prompt below into Codex, Claude Code, or Cursor:

```text
Read https://ringavity.org/skill.md and connect RingAvity.
```

### ⚙️ Attach a GPU Compute Node

Open **[Compute Node Setup](https://ringavity.org/runtime)** (or **[Node Manager](https://ringavity.org/workspace?nodes=1)**), or pull the container image **[`ghcr.io/ringavity/runtime:1.0.0-cu124`](https://github.com/orgs/RingAvity/packages/container/package/runtime)**, to pair a local workstation or remote GPU server (`CUDA 12.4`: Boltz-2.2.1 · GNINA 1.1 · OpenMM 8.4 · GFN2-xTB 6.8.0) via SSH forwarding or the lightweight node connector.

---

## 👥 Research Team & Licensing

[Interactive Benchmarks](https://ringavity.github.io/RingAvity-Benchmarks/) &nbsp;·&nbsp; [Evaluation Repository](https://github.com/RingAvity/RingAvity-Benchmarks) &nbsp;·&nbsp; [Data Licenses](DATA_LICENSES.md) &nbsp;·&nbsp; [MIT License](LICENSE) &nbsp;·&nbsp; [Issues](https://github.com/RingAvity/RingAvity/issues)

Developed by **Yaqi Wu**<sup>1†</sup> <a href="https://orcid.org/0009-0002-4357-1324" title="ORCID: 0009-0002-4357-1324"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a>, **Yuan Xu**<sup>2†</sup> <a href="https://orcid.org/0009-0007-7651-4226" title="ORCID: 0009-0007-7651-4226"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a>, **Shengyu Jia**<sup>1†</sup>, **Yuzhen Zhou**<sup>3</sup>, and **Kai Zhao**<sup>1\*</sup> <a href="https://orcid.org/0000-0003-0468-2128" title="ORCID: 0000-0003-0468-2128"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a> (<sup>†</sup>co-first authors; <sup>\*</sup>corresponding author):

1. *Fujian Key Laboratory of Developmental and Neural Biology, College of Life Sciences, Fujian Normal University, Fuzhou 350117, China*
2. *College of Computer and Cyber Security, Fujian Normal University, Fuzhou 350117, China*
3. *The Cross-Strait Scientific and Technological Innovation Hub of Flower Industry, National Long Term Scientific Research Base for Fujian Orchid Conservation, The Innovation and Application Engineering Technology Research Center of Ornamental Plant Germplasm Resources in Fujian Province, College of Landscape Architecture and Art, Fujian Agriculture and Forestry University, Fuzhou 350002, China*
