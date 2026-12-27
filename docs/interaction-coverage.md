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

## 成分层复现

完成原有 L2 图谱导入后，在仓库根目录运行：

```powershell
$PY = '.\backend\.venv\Scripts\python.exe'
& $PY scripts/ingredient_selftest.py
& $PY scripts/import_ingredients.py
& $PY scripts/import_ingredients.py --apply
& $PY scripts/evaluate_ingredients.py
& $PY backend/scripts/run_all_selftests.py --only dialogue query l6 ask graph
```

`--apply` 按 `data/processed/ingredient_review.csv` 在一个事务内替换本模块管理的关系。先预检，再串行同步。原有 `Drug` 和 `INTERACTS_WITH` 不合并、不改写。重建图谱或运行 `import_ddi.py --reset` 后要重新同步，因为重置会清掉来源为 ddinter 的成分边。应用旧版图谱时不能依赖成分回退。无需 PostgreSQL 迁移。

清单只启用 `verified` 单成分条目。核对通用名、剂型、成分来源及原始编号后才可加入。`verified` 表示项目数据核对，不是临床审核或针对具体厂家产品的证明。外文资料仅用于成分身份核对；例如阿司匹林与乙酰水杨酸的别名关系可查 [PubChem CID 2244](https://pubchem.ncbi.nlm.nih.gov/compound/2244)。复方乙酰水杨酸片保持待核实；不把艾司奥美拉唑归入奥美拉唑。

联用查询优先返回药品节点的直接记录。没有直接记录时，只有两端都能唯一对应已核对成分才查询成分药对。相同成分提示重复用药，不生成相互作用等级。分级不一致时列出全部等级并按已知最高等级提示。单端虽有其他成分记录，也不能据此判断本次组合可以同服。

## 试点验收

本机 8 个药品节点对应 4 个有效成分。重复同步两次后，数据库与清单的药名、成分中英文名、DDInter 编号、来源一致 8/8，无额外映射。全库有记录的节点由 1,803/5,666（31.8214%）变为 1,807/5,666（31.8920%）。新增阿司匹林片、阿司匹林肠溶片、硫酸氢氯吡格雷片、奥美拉唑肠溶胶囊。

|试点药对|结果|
|---|---:|
|全部无序组合|28|
|同成分提示，不计入分级命中|5|
|不同成分，原有直接命中|6|
|不同成分，新增成分命中|17|
|不同成分，与原始分片等级一致|23/23|

试点按用户遇到的问题选取，并非随机样本。清单一致性不是独立标注的映射准确率；分级一致性也不是对临床风险判断的验证。不能将试点结果外推到全库。下一步优先复核其余候选，再针对确认缺失的成分评估授权数据源。
