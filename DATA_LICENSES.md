# Data Sources, Licensing, and Attribution

RingAvity source code is licensed under the **MIT License** (`LICENSE`).
To maintain strict compliance with upstream scientific database licenses, **no restricted third-party bulk dumps (such as or PlantCyc/PMN flat files) or copyrighted full-text articles are redistributed in this repository.**

## 1. Bundled Mini Demo Knowledge Base (`data/demo/ringavity_demo.sqlite`)

The repository ships a compact (~3.8 MB) open-license SQLite knowledge base so researchers and reviewers can launch the complete workbench immediately via `docker compose up`. Every record in `ringavity_demo.sqlite` originates exclusively from permissively licensed public sources:

| Dataset | Scope in Demo KB | License | Attribution / Source |
|---|---|---|---|
| **UniProtKB / Swiss-Prot** | 120+ curated plant aromatic & horticultural enzymes (e.g., `AtPAL1`, `OfPAL1`, `CbBEAT`, `SAMT`, `4CL`, `EGS`) | **CC BY 4.0** | The UniProt Consortium — https://www.uniprot.org/ |
| **NCBI Protein / GenBank** | Curated plant floral-scent enzymes (e.g., *Jasminum sambac* `JsBEAT1` `UJH94663.1`, `JsBEAT2` `UJH94664.1`) | **Public Domain** | National Center for Biotechnology Information — https://www.ncbi.nlm.nih.gov/protein/ |
| **Rhea Reaction Database** | ~2,018 plant aromatic & secondary-metabolism reactions + 5 multi-step benzenoid demo pathways | **CC BY 4.0** | SIB Swiss Institute of Bioinformatics — https://www.rhea-db.org/ |
| **ChEBI** | ~660+ plant aromatic chemical entities with SMILES and cross-references | **CC BY 4.0** | EMBL-EBI ChEBI — https://www.ebi.ac.uk/chebi/ |
| **PubChem** | Core benzenoid/floral-scent metabolites (canonical SMILES, formulas, InChIKeys) | **Public Domain (CC0)** | NIH / NLM PubChem — https://pubchem.ncbi.nlm.nih.gov/ |

## 2. On-Demand Public APIs (Fetched Live at Runtime)

- **RCSB PDB** (CC0 1.0): Experimental crystal structures retrieved on demand.
- **AlphaFold Protein Structure Database** (CC BY 4.0): Predicted protein structures retrieved on demand.
- **PubChem PUG REST** (Public Domain) & **NCI Cactus**: 3D ligand conformers retrieved on demand.
- **Europe PMC / PubMed** (CC0 / OA metadata): Bibliographic metadata and open-access abstracts retrieved on demand.

## 3. Rebuilding the Full-Scale Knowledge Graph (User-Supplied Licensed Sources)

If your institution holds academic authorization to download the following upstream datasets, standard ingestion scripts are provided under `scripts/`:

- **Plant Metabolic Network (PMN / PlantCyc)** — Download authorized BioCyc flat files from https://plantcyc.org/ and import via `scripts/import_biocyc.py` / `scripts/materialize_pmn_release.py`.
- **Rhea & ChEBI (Full Releases)** — Download official CC BY 4.0 releases and run `scripts/import_public_sources.py` or `scripts/import_rhea_only.py`.
- **BRENDA** — Obtain directly from https://www.brenda-enzymes.org/ under BRENDA academic terms.

## Software Dual Licensing

- **Core platform, API, MCP server, skills, and GPU runtime container**: MIT License
- **Desktop workbench (`apps/harness`)**: Apache-2.0 License
