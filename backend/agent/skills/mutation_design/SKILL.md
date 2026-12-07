---
name: mutation-design
description: 真实研究上下文约束下的候选突变分析与比较
---

# 真实研究上下文约束下的候选突变分析与比较

## 触发场景

用户在当前Study中提出与本技能职责相符的科研问题。由轻量Skill Registry按意图和研究阶段按需加载，不同时注入所有Skill。

## 所需输入

study_id、WT序列、结构、编号映射、设计目标及可选用户位点。owner由服务器登录上下文固定，禁止接受模型传入的owner或本地文件路径。

## 可调用工具

analyze_mutation_sites, propose_mutation_candidates, validate_mutation, create_variant, get_active_site_evidence。全部来自平台Tool Registry，复用原有五页后端；不得执行任意命令或自建一套科学查询。

## 标准执行流程

确认WT序列和结构版本；读取确定性热点与功能证据；生成3—5个具体替换候选；逐项验证WT、链、编号和证据ID；以卡片展示理由、预期观察与状态；用户在变体页确认后才正式创建。每个真实调用记录run_id、study_id、输入、状态、来源、输出对象与时间。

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

不得仅凭酶名称猜编号，不得预先宣称效率提升。候选不足时返回实际通过校验数量，不能为了凑数伪造。遇到上下文409冲突先重新读取Study，不重放过期写入；取消或服务器重启后标记中断，复用已保存结果，不假装已完成。

## 使用示例

用户：“针对当前酶的底物结合构象给出几个可比较的单点方案”

先读取当前Study，再调用本技能中必要工具，输出科研对象卡片、来源和可操作的专业页面入口。涉及写入则生成requires_confirmation=true的卡片，由用户确认执行。

