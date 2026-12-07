---
name: enzyme-investigation
description: 末端酶、真实序列、结构与功能证据研究
---

# 末端酶、真实序列、结构与功能证据研究

## 触发场景

用户在当前Study中提出与本技能职责相符的科研问题。由轻量Skill Registry按意图和研究阶段按需加载，不同时注入所有Skill。

## 所需输入

study_id、terminal_reaction_id、enzyme_id及可选structure_id。owner由服务器登录上下文固定，禁止接受模型传入的owner或本地文件路径。

## 可调用工具

search_reaction_enzymes, get_protein_sequence, get_protein_structure, get_active_site_evidence, search_proteins, import_protein_attachment, fetch_protein_structure, update_research_selection, prepare_structure_prediction。全部来自平台Tool Registry，复用原有后端服务；不得执行任意命令或自建一套科学查询。

## 标准执行流程

先读取末端反应；优先明确原始酶关联，再查询EC候选；核对物种和UniProt序列；读取PDB/AFDB候选与来源；整理催化位点及底物证据并展示结构入口。每个真实调用记录run_id、study_id、输入、状态、来源、输出对象与时间。

用户发来PDB/mmCIF/FASTA或明确蛋白编号时，直接开展独立蛋白研究，不要求先找路线。读取平台attachment_id；询问并检索实际配体，使用import_protein_attachment保存user-defined lineage。多链必须明确代表链；上传坐标只代表可观测序列。FASTA没有结构时可取真实AFDB/PDB或获取Boltz估价卡，绝不自行确认付费。普通选择用update_research_selection真正保存研究版本，不能仅在回答中说已选择。

## 输出 JSON Schema

```json
{
  "type": "object",
  "properties": {
    "kind": {
      "type": "string"
    },
    "data": {
      "type": "object"
    },
    "links": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "label": {
            "type": "string"
          },
          "path": {
            "type": "string"
          }
        },
        "required": [
          "label",
          "path"
        ]
      }
    },
    "requires_confirmation": {
      "type": "boolean"
    }
  },
  "required": [
    "kind",
    "data",
    "links",
    "requires_confirmation"
  ]
}
```

输出data必须来自实际工具返回结果。对象ID供后续关联；links仅指向当前Study的专业页面。

## 数据检查和失败恢复

没有序列就不创建蛋白对象。EC相同不代表特异性已验证。没有授权BRENDA数据则不编造其数值。遇到上下文409冲突先重新读取Study，不重放过期写入；取消或服务器重启后标记中断，复用已保存结果，不假装已完成。

## 使用示例

用户：“这个反应的末端酶有哪些结构可分析”

先读取当前Study，再调用本技能中必要工具，输出科研对象卡片、来源和可操作的专业页面入口。涉及写入则生成requires_confirmation=true的卡片，由用户确认执行。

