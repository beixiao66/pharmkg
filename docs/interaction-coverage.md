# 联用数据覆盖审计

在仓库根目录用后端虚拟环境运行 `python scripts/audit_interactions.py`。依赖当前 Neo4j、`data/processed/drug_name_mapping.csv` 和本机 DDInter 八个 CSV 分片；不联网、不改图。明细在 `_tmp/interaction_audit.csv`，不随仓库分发。

基线：排除 `quality=junk` 后共 5,666 个 Drug，分片中有 1,939 个不同英文名。每个 Drug 按以下顺序只计一次：

|类别|数量|判定|
|---|---:|---|
|direct|1,803|至少有一条直接相互作用边，节点覆盖率 31.8214%|
|special_review|835|复方、特殊剂型等关键词或多个候选|
|mapping_candidate|187|仅名称归一化后有唯一英文候选，原始分片存在该名|
|candidate_absent_in_raw|0|候选在映射表但不在当前分片|
|unresolved|2,841|现有规则没有候选|

归一化只用于排查，不用于临床推断或线上关联。关键词不能检出所有特殊剂型。映射表本身源自 DDInter，候选缺失数为零不能证明没有真实缺口。未解析药品需先核实成分，不能直接归因为数据源缺失。节点覆盖也不是任意药对的命中率。
