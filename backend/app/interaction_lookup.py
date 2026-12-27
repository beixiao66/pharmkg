"""药对查询及可回放的证据子图。"""
from app.interaction_guidance import LEVEL_INFO, guidance


PAIR_QUERY = '''UNWIND $pairs AS pair
MATCH (leftDrug:Drug {name:pair[0]}), (rightDrug:Drug {name:pair[1]})
WITH leftDrug, rightDrug,
     [(leftDrug)-[edge:INTERACTS_WITH]-(rightDrug) | edge{.level,.source}] AS direct,
     [(leftDrug)-[link:HAS_INGREDIENT {status:'verified',owner:'pharmkg-ingredient-v1'}]->(item:Ingredient)
        | item{.id,.name,.name_en,reference:link.source}] AS first,
     [(rightDrug)-[link:HAS_INGREDIENT {status:'verified',owner:'pharmkg-ingredient-v1'}]->(item:Ingredient)
        | item{.id,.name,.name_en,reference:link.source}] AS second
OPTIONAL MATCH (one:Ingredient)-[record:INGREDIENT_DDI {owner:'pharmkg-ingredient-v1',source:'ddinter'}]-(two:Ingredient)
WHERE size(first)=1 AND size(second)=1 AND one.id=first[0].id AND two.id=second[0].id AND one <> two
RETURN leftDrug.name AS drug_a, rightDrug.name AS drug_b, direct, first, second,
       EXISTS { MATCH (leftDrug)-[:INTERACTS_WITH]-(:Drug) } AS left_direct,
       EXISTS { MATCH (rightDrug)-[:INTERACTS_WITH]-(:Drug) } AS right_direct,
       [item IN first+second WHERE EXISTS {
          MATCH (ingredient:Ingredient)-[:INGREDIENT_DDI {owner:'pharmkg-ingredient-v1',source:'ddinter'}]-(:Ingredient)
          WHERE ingredient.id=item.id } | item.id] AS covered_ids,
       collect(record{.level,.source}) AS indirect'''


def resolve_pair(row):
    names = [row['drug_a'], row['drug_b']]
    mappings = [row['first'], row['second']]
    ingredients = [items[0] for items in mappings if len(items) == 1]
    same = len(ingredients) == 2 and ingredients[0]['id'] == ingredients[1]['id']
    missing = [name for name, direct, items in zip(names, (row['left_direct'], row['right_direct']), mappings)
               if not direct and not (len(items) == 1 and items[0]['id'] in row['covered_ids'])]
    records = row['direct'] or (row['indirect'] if len(ingredients) == 2 and not same else [])
    method = 'direct' if row['direct'] else 'ingredient' if records or same else 'none'
    levels = {record['level'] if record['level'] in LEVEL_INFO else 'Unknown' for record in records}
    ordered = [level for level in LEVEL_INFO if level in levels]
    result = guidance(bool(records), ordered[0] if ordered else None, missing=missing)
    result.update(match_method=method, source=records[0]['source'] if records else None,
                  ingredients=ingredients if method == 'ingredient' else [], levels=ordered)
    if method == 'ingredient':
        path = '；'.join(f"{name} → {item['name']}（{item['id']}）" for name, item in zip(names, ingredients))
        if same:
            result.update(interaction_status='same_ingredient', level_label='成分重复', missing_drugs=[],
                          note=f'两种药品含有相同有效成分：{path}。',
                          risk_hint='可能重复用药。请先咨询医生或药师，不要自行叠加或停药。')
        else:
            result['note'] = f'按有效成分匹配 DDInter：{path}。这是成分间的记录，不是针对这两个制剂的直接研究。'
    elif method == 'none' and any(len(items) > 1 for items in mappings):
        result.update(interaction_status='mapping_conflict', level_label='成分待核实',
                      note='存在多条成分映射，未自动推断相互作用。')
    elif method == 'none' and not missing and not (row['left_direct'] and row['right_direct']):
        result['note'] = '未查到这对药品的直接记录，当前成分映射范围有限，无法完成该组合的成分核对。'
    if len(ordered) > 1:
        result['note'] += f"记录分级不一致（{'、'.join(ordered)}），按已知最高等级提示，请向药师核实。"
    return result


def lookup_pairs(session, pairs):
    if not pairs:
        return {}
    rows = session.run(PAIR_QUERY, pairs=pairs)
    results = {(row['drug_a'], row['drug_b']): resolve_pair(row) for row in rows}
    if len(results) != len(pairs):
        raise ValueError('药品节点缺失，无法完成联用查询')
    return results


def pair_evidence(session, names):
    pair = tuple(names)
    result = lookup_pairs(session, [pair])[pair]
    nodes, edges = [], []
    endpoints = list(names)
    if result['levels'] or result['ingredients']:
        nodes = [dict(label='Drug', name=name, props={'name': name}) for name in names]
    for index, item in enumerate(result['ingredients']):
        endpoint = f"{item['name']}（{item['id']}）"
        if endpoint not in endpoints:
            nodes.append(dict(label='Ingredient', name=endpoint, props=item))
        endpoints[index] = endpoint
        edges.append({'type': 'HAS_INGREDIENT', 'from': names[index], 'to': endpoint,
                      'props': {'source': item['reference'], 'status': 'verified'}})
    for level in result['levels']:
        edges.append({'type': 'INGREDIENT_DDI' if result['ingredients'] else 'INTERACTS_WITH',
                      'from': endpoints[0], 'to': endpoints[1], 'props': {'level': level, 'source': result['source']}})
    return PAIR_QUERY, dict(nodes=nodes, edges=edges, interaction=result, cypher=PAIR_QUERY,
                            params={'pairs': [pair]}, rows=[(level,) for level in result['levels']])
