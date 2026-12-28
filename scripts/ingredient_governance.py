"""按完整处方核验，单药增量同步。"""
from collections import defaultdict
from urllib.parse import urlsplit
import re

from audit_interactions import candidate_key

OWNER = 'pharmkg-ingredient-v1'
LIMITS = {'drug': 200, 'ingredient': 120, 'english': 200, 'ddinter_id': 32, 'source': 500}


class MappingError(ValueError):
    pass


def validate_mapping(row, mapping, records):
    return _component(row, mapping, raw_ingredients(records), False)


def _component(row, mapping, observed, compound):
    clean = {}
    for field, limit in LIMITS.items():
        value = row.get(field)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
            raise MappingError(f'映射字段缺失或超长：{field}')
        clean[field] = value.strip()
    if re.search('缓释|控释|注射|滴眼|外用|软膏|吸入|喷雾', clean['drug']):
        raise MappingError('特殊剂型需线下核验')
    if not compound and '复方' in clean['drug']:
        raise MappingError('复方制剂请至少录入两种不同的有效成分')
    if not compound and candidate_key(clean['drug']) != candidate_key(clean['ingredient']):
        raise MappingError('药名与成分无法对应，请线下复核')
    try:
        source = urlsplit(clean['source'])
        if source.scheme != 'https' or not source.hostname or source.username or not source.path.strip('/'):
            raise ValueError
    except ValueError as exc:
        raise MappingError('请提供可追溯的 HTTPS 说明书或证据链接') from exc
    if mapping.get(clean['english'], {}).get('cn_name') != clean['ingredient']:
        raise MappingError('成分中文名与本地 DDInter 英文药名映射不一致')
    if observed.get(clean['ddinter_id']) != {clean['english']}:
        raise MappingError('DDInter 编号与英文成分名未在原始记录中唯一对应')
    return clean


def validate_formula(row, mapping, records, *, observed=None):
    parts = row.get('components') or [row]
    compound = len(parts) > 1
    if compound and not row.get('complete'):
        raise MappingError('请对照本制剂说明书核实全部有效成分后再提交')
    if observed is None:
        observed = raw_ingredients(records)
    checked = []
    for index, part in enumerate(parts, 1):
        try:
            clean = _component(dict(part, drug=row['drug'], source=row['source']), mapping, observed, compound)
        except MappingError as exc:
            raise MappingError(f'第 {index} 项：{exc}') from exc
        if any(any(item[key] == clean[key] for key in ('ddinter_id', 'ingredient', 'english')) for item in checked):
            raise MappingError(f'第 {index} 项与此前成分重复')
        checked.append(clean)
    if compound:
        drug_key = candidate_key(row['drug'].removeprefix('复方'))
        keys = [candidate_key(item['ingredient']) for item in checked]
        if not drug_key or not any(key and key in drug_key for key in keys):
            raise MappingError('药名与所列成分无法对应，请线下复核')
        if '复方' not in row['drug'] and not all(key and key in drug_key for key in keys):
            raise MappingError('非复方药名与成分列表不一致，请核实具体制剂')
        formula = '|'.join(sorted(item['ddinter_id'] for item in checked))
        for item in checked:
            item['formula'] = formula
    return checked


def raw_ingredients(records):
    names = defaultdict(set)
    for record in records:
        for key, name in (('DDInterID_A', 'Drug_A'), ('DDInterID_B', 'Drug_B')):
            names[record[key]].add(record[name])
    return names


def sync_approved(transaction, row, mapping, records, apply=True):
    """预检和写入共用校验；仅补齐缺失的单药映射和成分相互作用。"""
    raw_names = raw_ingredients(records)
    parts = validate_formula(row, mapping, records, observed=raw_names)
    targets = {part['ddinter_id'] for part in parts}
    formula = parts[0].get('formula')
    nodes = transaction.run('''MATCH (ingredient:Ingredient)
        RETURN ingredient.id AS id, coalesce(ingredient.name,'') AS name,
               coalesce(ingredient.name_en,'') AS name_en''').data()
    known = {}
    for node in nodes:
        if not node['id'] or node['id'] in known:
            raise MappingError('图谱中存在无编号或重复的 Ingredient 节点')
        known[node['id']] = (node['name'], node['name_en'])
    for part in parts:
        target = part['ddinter_id']
        desired = (part['ingredient'], part['english'])
        if target in known and known[target] != desired:
            raise MappingError('图谱中相同 DDInter 编号的成分属性冲突')
        known[target] = desired
    for identity, (_, english) in known.items():
        if raw_names.get(identity) != {english}:
            raise MappingError(f'成分节点与 DDInter 原始编号或英文名冲突：{identity}')
    drugs = transaction.run('''MATCH (drug:Drug {name:$drug}) WHERE coalesce(drug.quality,'') <> 'junk'
        OPTIONAL MATCH (drug)-[edge:HAS_INGREDIENT]->(item)
        RETURN count(DISTINCT drug) AS total, collect(edge{.owner,.source,.status,.formula,id:item.id}) AS links''',
        drug=row['drug']).single()
    if drugs['total'] != 1:
        raise MappingError('图谱中未唯一找到该非垃圾药品节点')
    links = drugs['links']
    if links and (len(links) != len(parts) or {link['id'] for link in links} != targets
                  or any(link['owner'] != OWNER or link['source'] != row['source'] or link['status'] != 'verified'
                         or link.get('formula') != formula for link in links)):
        raise MappingError('该药品已有其他成分或证据来源，不允许覆盖')
    levels = defaultdict(set)
    for record in records:
        left, right = record['DDInterID_A'], record['DDInterID_B']
        if left != right and (left in targets or right in targets):
            levels[tuple(sorted((left, right)))].add(record['Level'])
    expected = {}
    for key, values in levels.items():
        if len(values) != 1 or next(iter(values)) not in {'Major', 'Moderate', 'Minor', 'Unknown'}:
            raise MappingError('DDInter 原始分级冲突或无法识别')
        if all(identity in known for identity in key):
            expected[key] = next(iter(values))
    edges = transaction.run('''MATCH (left:Ingredient)-[edge:INGREDIENT_DDI {owner:$owner,source:'ddinter'}]-(right:Ingredient)
        WHERE left.id < right.id AND left.id IN $known AND right.id IN $known
        RETURN left.id AS left, right.id AS right, edge.level AS level''',
        owner=OWNER, known=list(known)).data()
    present = defaultdict(list)
    for edge in edges:
        key = (edge['left'], edge['right'])
        if targets.intersection(key):
            present[key].append(edge['level'])
    for key, values in present.items():
        if len(values) != 1 or expected.get(key) != values[0]:
            raise MappingError(f'现有成分相互作用分级与原始 DDInter 冲突：{key[0]} / {key[1]}')
    missing = [dict(left=key[0], right=key[1], level=level)
               for key, level in sorted(expected.items()) if key not in present]

    if not apply:
        return row
    for part in parts:
        transaction.run('''MERGE (ingredient:Ingredient {id:$id})
            ON CREATE SET ingredient.name=$name, ingredient.name_en=$english''',
            id=part['ddinter_id'], name=part['ingredient'], english=part['english']).consume()
        written = transaction.run('''MATCH (drug:Drug {name:$drug}), (ingredient:Ingredient {id:$id})
            WHERE coalesce(drug.quality,'') <> 'junk'
            MERGE (drug)-[link:HAS_INGREDIENT {owner:$owner, status:'verified', source:$source}]->(ingredient)
            SET link.formula=$formula RETURN count(link) AS total''',
            drug=row['drug'], id=part['ddinter_id'], owner=OWNER, source=row['source'], formula=formula).single()
        if written['total'] != 1:
            raise MappingError('药品成分写入数量不符，整组回滚')
    if missing:
        written = transaction.run('''UNWIND $pairs AS pair
            MATCH (left:Ingredient {id:pair.left}), (right:Ingredient {id:pair.right})
            MERGE (left)-[:INGREDIENT_DDI {owner:$owner, source:'ddinter', level:pair.level}]->(right)
            RETURN count(*) AS total''', pairs=missing, owner=OWNER).single()
        if written['total'] != len(missing):
            raise MappingError('成分相互作用写入数量不符，整组回滚')
    return row
