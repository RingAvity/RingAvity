---
name: pathway-research
description: 目标产物解析与植物生物合成路线比较
---

# 目标产物解析与植物生物合成路线比较

## 触发场景

用户在当前Study中提出与本技能职责相符的科研问题。由轻量Skill Registry按意图和研究阶段按需加载，不同时注入所有Skill。

## 所需输入

目标名称或化学ID、study_id、plant_organism。owner由服务器登录上下文固定，禁止接受模型传入的owner或本地文件路径。

## 可调用工具

search_compounds, get_biosynthesis_routes, get_route_detail, get_terminal_reaction, create_research_study, update_research_selection。全部来自平台Tool Registry，复用原有后端服务；不得执行任意命令或自建一套科学查询。

## 标准执行流程

先取得准确化学身份；读取当前Study的路线；比较物种、来源、反应方向；识别产物对应末端反应和实际底物；展示路径卡并让用户选定路线。每个真实调用记录run_id、study_id、输入、状态、来源、输出对象与时间。

用户明确让Agent创建/继续研究时，检索真实化合物后调用create_research_study，并用稳定幂等key；不要停留在口头建议。用户授权选择或要求Agent挑选时，以真实来源/物种依据选择路线和反应，update_research_selection写入当前revision。不确定或实质歧义才问用户。创建新研究不迁移原会话审计，后续工具指向新Study并返回真实链接。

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

不把示意图连线当作完整反应，不将物种预测冒充实验事实。标识歧义时返回候选身份供选择。遇到上下文409冲突先重新读取Study，不重放过期写入；取消或服务器重启后标记中断，复用已保存结果，不假装已完成。

## 使用示例

用户：“帮我研究水杨酸甲酯的植物合成路径”

先读取当前Study，再调用本技能中必要工具，输出科研对象卡片、来源和可操作的专业页面入口。涉及写入则生成requires_confirmation=true的卡片，由用户确认执行。

