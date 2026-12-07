---
name: docking-research
description: 真实计算计划、执行状态及WT/变体结果比较
---

# 真实计算计划、执行状态及WT/变体结果比较

## 触发场景

用户在当前Study中提出与本技能职责相符的科研问题。由轻量Skill Registry按意图和研究阶段按需加载，不同时注入所有Skill。

## 所需输入

study_id、结构ID、底物ID、链、搜索盒与受控计算参数。owner由服务器登录上下文固定，禁止接受模型传入的owner或本地文件路径。

## 可调用工具

get_docking_readiness, propose_docking_box, prepare_docking_plan, submit_docking_job, get_docking_status, get_docking_results, compare_docking_results。全部来自平台Tool Registry，复用原有后端服务；不得执行任意命令或自建一套科学查询。

## 标准执行流程

确认实际反应底物与兼容结构；构建配置预览；返回用户确认卡；调用现有队列状态和结果服务；按相同准备、配体、搜索盒、评分协议比较WT与变体。每个真实调用记录run_id、study_id、输入、状态、来源、输出对象与时间。

独立蛋白研究使用已保存user-defined lineage中用户明确选择的真实ligand，不虚构来源反应。先get_docking_readiness；上传WT由用户在卡片完成结构复核，模型不能代替确认。缺少ligand身份或pocket/搜索盒就问用户，不猜参数。用户明确残基后可propose_docking_box；结果只是已选残基邻域，不是已验证口袋。prepare_docking_plan会实际保存无计算的计划并跑现有校验，用户在Agent内查看精确配置并点击后才提交原queue，随后计算页/Records查看。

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

工具不直接提交GPU。付费任务只经用户点击现有确认端点执行。网络不确定时先对账，不能自动重复收费；缺结果不生成分数。遇到上下文409冲突先重新读取Study，不重放过期写入；取消或服务器重启后标记中断，复用已保存结果，不假装已完成。

## 使用示例

用户：“为当前WT和选定变体准备一个对接比较计划”

先读取当前Study，再调用本技能中必要工具，输出科研对象卡片、来源和可操作的专业页面入口。涉及写入则生成requires_confirmation=true的卡片，由用户确认执行。

