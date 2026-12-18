# 脚本规则操作

`script-assist --config 产品.json --plan 改动.json` 的改动文件仅描述规则。每次至多 32 条，按顺序执行，每一步都必须满足产品配置约束。不要写入代码、命令或文件路径。

```json
{"steps":[
  {"op":"add_type","key":"缺料"},
  {"op":"signal","key":"缺料Result","value":"缺料"},
  {"op":"alias_contains","key":"胶滴","value":"污点"}
]}
```

| op | key | value |
|---|---|---|
| add_type / remove_type | 类型名 | 留空 |
| rename_type | 旧名 | 新名，自动同步引用 |
| order | 留空 | 已有类型全部列出，用短横线分隔 |
| alias_contains / alias_exact | 包含或全等的原始标签 | 目标类型 |
| remove_contains / remove_exact | 对应匹配方式的原标签 | 留空 |
| signal / remove_signal | 独立信号变量名，以 Result 结尾 | 设置时填目标类型，移除时留空 |
| ai | 留空 | on 或 off |
| add_channel | 新检测路名称 | 判定变量名，另用 source 指定标签数组变量名 |
| channel | 已有 AI 检测路名称 | on 或 off |

新增一路的示例为 `{"op":"add_channel","key":"背面","value":"backResult","source":"BackLabels"}`。该操作保留原检测路，启用 AI 并将产品配置升级为 /2。仍须在 VM 中确认新路的实际订阅。

未用字段可省略。四种标签操作可加 `source` 指定检测路名称，省略表示全部来源。重复设置相同键会更新其目标，改匹配方式须先移除原规则。新增目标后再引用，移除目标前先处理引用。不会修改原输入、输出的固定名称或执行自定义 C#。
