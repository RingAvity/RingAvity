---
name: study-synthesis
description: 按实际研究对象汇总Study并生成可追溯报告
---

# 按实际研究对象汇总Study并生成可追溯报告

## 触发场景

用户在当前Study中提出与本技能职责相符的科研问题。由轻量Skill Registry按意图和研究阶段按需加载，不同时注入所有Skill。

## 所需输入

study_id、选中路线/蛋白/变体、已归档结果与用户笔记。owner由服务器登录上下文固定，禁止接受模型传入的owner或本地文件路径。

## 可调用工具

get_study_context, get_research_records, save_research_note, generate_study_report, compare_docking_results。全部来自平台Tool Registry，复用原有五页后端；不得执行任意命令或自建一套科学查询。

## 标准执行流程

读取当前上下文及历史；汇总准确身份、路线来源、结构版本、设计候选和真实计算产物；区分已完成/候选/待确认对象；返回报告卡和导出入口；笔记写入必须确认。每个真实调用记录run_id、study_id、输入、状态、来源、输出对象与时间。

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

不通过总结创造计算结论或补不存在的证据。未完成和失败任务保留真实状态。历史恢复生成新版本而不删除旧产物。遇到上下文409冲突先重新读取Study，不重放过期写入；取消或服务器重启后标记中断，复用已保存结果，不假装已完成。

## 使用示例

用户：“汇总这个研究中的路线选择和WT/变体比较”

先读取当前Study，再调用本技能中必要工具，输出科研对象卡片、来源和可操作的专业页面入口。涉及写入则生成requires_confirmation=true的卡片，由用户确认执行。

