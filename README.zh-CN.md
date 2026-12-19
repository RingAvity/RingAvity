<div align="center">
  <a href="https://ringavity.org"><img src="assets/ringavity-logo.png" width="76" alt="RingAvity Logo"></a>
  <h1>RingAvity</h1>
  <p><strong>面向植物苯环类/苯丙烷类酶发现与理性设计的开源科研智能体 Harness 平台</strong></p>
  <p><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong></p>
  <p>
    <a href="https://github.com/RingAvity/RingAvity/releases"><img alt="Release" src="https://img.shields.io/github/v/release/RingAvity/RingAvity?label=release&amp;logo=github&amp;color=6346c5"></a>
    <a href="LICENSE"><img alt="License: MIT / Apache-2.0" src="https://img.shields.io/badge/license-MIT_%7C_Apache--2.0-478569"></a>
    <a href="https://ringavity.org/download"><img alt="桌面客户端" src="https://img.shields.io/badge/desktop-Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-596476"></a>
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
    <a href="https://ringavity.org/workspace"><img src="assets/workbench/buttons/zh-workspace.svg" height="38" alt="在线工作台"></a>
    <a href="https://ringavity.org/download"><img src="assets/workbench/buttons/zh-download.svg" height="38" alt="桌面客户端"></a>
    <a href="https://ringavity.org/skills"><img src="assets/workbench/buttons/zh-skills.svg" height="38" alt="Skills &amp; MCP"></a>
    <a href="https://ringavity.org/runtime"><img src="assets/workbench/buttons/zh-runtime.svg" height="38" alt="计算节点"></a>
  </p>
</div>

[![RingAvity 首页与交互式三维结构](assets/workbench/zh-home.png)](https://ringavity.org/)

---

## ✨ 核心能力与架构定位

**RingAvity** 是面向园艺花香及苯环类/苯丙烷类植物酶发现与理性设计的开源科研智能体 Harness 平台。系统将模型无关的大语言模型调度与可溯源植物酶学知识库、程序化催化核心校验以及分级物理计算深度解耦：

- **📚 植物酶学 MCP 知识库** — 整合 2000–2026 年 **59,772 篇**文献、**889,983 条**检索片段、**371,172 条**关系记录与 **185,679 条**规范反应，对齐 UniProt、RCSB PDB、PMN、Rhea、BRENDA 与 PubChem，并通过标准 MCP 接口联动 PubMed / Europe PMC 实时检索。
- **🧭 混合式交互研究画布** — 在同一共享工作台内融合自然语言 **RingAgent** 与聚合检索、代谢路径选酶、三维结构交互查看、残基位点标注及分子动力学轨迹回放，点选对象与引文出处无缝带入对话。
- **🖥️ 本地桌面 Harness 客户端** — 支持 Windows、macOS 与 Linux 原生运行，在本地持久化保存序列、结构化轮次状态与候选指标，内置本地文件读写与 Python/Node/终端代码执行工具，自由接入本地或外部大模型接口。
- **⚡ 分级物理验证运行时** — 将秒级含辅因子 **Boltz-2.2.1** 共折叠与 **GNINA 1.1** 口袋对接，平滑衔接至容器化 GPU 节点的 **OpenMM 8.4** 显式 TIP3P 动力学与 **GFN2-xTB** 量子能垒扫描。

---

## 🔬 典型科研工作流

### 📚 循证文献与多库聚合检索

在**[查文献](https://ringavity.org/workspace?view=research&tab=papers)**页面输入物种或酶名（如 `Jasminum sambac`），可统一检索站内语料与 PubMed / Europe PMC 在线文献。选中目标文献后点击「引用」，文献标题与原始链接将保留在当前共享画布中，供 RingAgent 在多轮设计中持续溯源。

[![检索茉莉相关文献与原文入口](assets/workbench/zh-papers.png)](https://ringavity.org/workspace?view=research&tab=papers)

### 🧬 代谢路径选酶与在线三维残基检视

在**[查数据库](https://ringavity.org/catalog)**检索目标代谢物（如 `苯甲醇`）并查看关联代谢路径，可在反应节点上直接筛选对应候选酶，随即调取 RCSB PDB 或 AlphaFold 三维模型。支持实时旋转观察、按编号精确定位口袋残基，并一键将选定结构与位点上下文交由 RingAgent 探索改造方案。

[![在代谢路径图上筛选候选酶](assets/workbench/zh-route.png)](https://ringavity.org/catalog)

[![三维结构画布：残基定位与位点标注](assets/workbench/zh-structure.png)](https://ringavity.org/catalog)

### 🤖 按输入类型的快捷入口

| 输入资料 | 推荐操作流程 |
| :--- | :--- |
| 🧪 **化合物 / 代谢物名称** | 检索目标物并打开**参考路径**，在反应步骤上原地挑选候选酶并核对物种与 EC 注释。 |
| 🧬 **FASTA 序列文件** | 拖入**序列文件**建立项目基准；每轮提交前由程序自动锁定 `HXXXD` / `DFGWG` 保守催化核心。 |
| 📈 **分子动力学轨迹** | 打开**[分子动力学](https://ringavity.org/workspace?view=research&tab=dynamics)**加载多模型 PDB 或 `.dcd` / `.xtc` 轨迹，拖动时间轴逐帧对比构象与统计曲线。 |

---

## 📊 核心基准评测与实测验证

完整评测数据表与交互式可视化结果同步发布于 **[RingAvity Benchmarks](https://ringavity.github.io/RingAvity-Benchmarks/)** 与 **[`RingAvity-Benchmarks`](https://github.com/RingAvity/RingAvity-Benchmarks)**。

| 评测维度 | 基准规模 | 实测表现 |
| :--- | :--- | :--- |
| **📖 跨模型溯源问答** | 12 套系统 × 360 道分层植物酶问答 | **89.7%** 盲审准确率（27B 开源模型在溯源问答上超越全部 7 个单体大模型） |
| **🔎 长尾园艺酶检索** | 100 道高/中/长尾低资源分层查询 | 长尾低资源档 Recall@5 达 **100.0%**（`33/33`） |
| **🛡️ 80 靶标单轮设计审计** | 80 个跨类群靶标 × 五项硬性指标（`960` 份） | **97.5%–100.0%** 综合可行率 · 催化核心错改 **0 次** |
| **🔄 多轮工作流消融** | 12 项多轮植物酶改造任务 | **91.7%** 任务完成率 · **0.0%** 残基/上下文漂移 |
| **⚗️ 显式水动力学实测** | 茉莉 `JsBEAT1` 及跨物种 BAHD 对照 | `JsBEAT1` 严格 NAC 提高 **6.8×**（15 ns）· `PhCFAT` **3/3** 与 `DBAT R363H` **29.7×** 滞留 |

---

## 🖥️ 本地 Harness 客户端、Skills/MCP 与计算节点

### 📦 桌面客户端

**[下载桌面 Harness 客户端](https://ringavity.org/download)** — 本地项目持久化管理、结构化轮次追踪、本地文件读写与代码执行以及自有大模型接入：

- [Windows x64](https://ringavity.org/api/v1/downloads/RingAvity-win32-x64.zip) &nbsp;·&nbsp; [macOS Apple silicon](https://ringavity.org/api/v1/downloads/RingAvity-darwin-arm64.zip) &nbsp;·&nbsp; [Linux x64](https://ringavity.org/api/v1/downloads/RingAvity-linux-x64.tar.gz) &nbsp;·&nbsp; [GitHub Releases (v1.0.0)](https://github.com/RingAvity/RingAvity/releases/tag/v1.0.0)

### 🧩 将 RingAvity Skills & MCP 接入外部智能体

访问 **[Skills & MCP 配置页](https://ringavity.org/skills)**，或直接将下方指令发送给 Codex、Claude Code 或 Cursor：

```text
Read https://ringavity.org/skill.md and connect RingAvity.
```

### ⚙️ 挂载 GPU 计算节点

前往 **[计算节点配置](https://ringavity.org/runtime)**（或工作台**[节点管理](https://ringavity.org/workspace?nodes=1)**），或直接拉取容器镜像 **[`ghcr.io/ringavity/runtime:1.0.0-cu124`](https://github.com/orgs/RingAvity/packages/container/package/runtime)**，通过轻量级节点连接器或 SSH 端口转发将本机工作站或远端 GPU 服务器（预封装 `CUDA 12.4`：Boltz-2.2.1 · GNINA 1.1 · OpenMM 8.4 · GFN2-xTB 6.8.0）接入研究闭环。

---

## 👥 研发团队与开源许可

[交互式评测预览](https://ringavity.github.io/RingAvity-Benchmarks/) &nbsp;·&nbsp; [评测数据仓库](https://github.com/RingAvity/RingAvity-Benchmarks) &nbsp;·&nbsp; [数据来源与许可说明](DATA_LICENSES.md) &nbsp;·&nbsp; [MIT 开源协议](LICENSE) &nbsp;·&nbsp; [问题反馈](https://github.com/RingAvity/RingAvity/issues)

研发团队：**吴亚祺**<sup>1†</sup> <a href="https://orcid.org/0009-0002-4357-1324" title="ORCID: 0009-0002-4357-1324"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a>、**徐愿**<sup>2†</sup> <a href="https://orcid.org/0009-0007-7651-4226" title="ORCID: 0009-0007-7651-4226"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a>、**贾晟宇**<sup>1†</sup>、**周育真**<sup>3</sup>、**赵凯**<sup>1\*</sup> <a href="https://orcid.org/0000-0003-0468-2128" title="ORCID: 0000-0003-0468-2128"><img src="assets/orcid.svg" alt="ORCID" width="14" height="14"></a>（<sup>†</sup>共同第一作者；<sup>\*</sup>通讯作者）：

1. *福建师范大学生命科学学院，福建省发育与神经生物学重点实验室，福州 350117*
2. *福建师范大学计算机与网络空间安全学院，福州 350117*
3. *福建农林大学风景园林与艺术学院，海峡两岸花卉产业科技创新中心，福建兰花保护国家长期科研基地，福建省观赏植物种质资源创新与应用工程技术研究中心，福州 350002*
