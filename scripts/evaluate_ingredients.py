"""只读验收：清单与图一致性、原始分级、直接与成分匹配增量。"""
import csv
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from audit_interactions import driver, drug_inventory
from import_ingredients import OWNER, REVIEW, load_records
from app.interaction_lookup import lookup_pairs


def evaluate(session):
    with REVIEW.open(encoding='utf-8-sig', newline='') as source:
        expected = Counter((row['drug'], row['ddinter_id'], row['ingredient'], row['english'], row['source'])
                           for row in csv.DictReader(source) if row['status'] == 'verified')
    from app.ingredient_governance import approved_mapping_rows
    for row in approved_mapping_rows():
        parts = row.get('components') or [row]
        expected.update((row['drug'], part['ddinter_id'], part['ingredient'], part['english'], row['source'])
                        for part in parts)
    actual = Counter(tuple(row.values()) for row in session.run('''
        MATCH (drug:Drug)-[link:HAS_INGREDIENT {owner:$owner,status:'verified'}]->(item:Ingredient)
        RETURN drug.name, item.id, item.name, item.name_en, link.source''', owner=OWNER))
    if not expected or actual != expected:
        raise ValueError(f'请先同步映射，缺失 {sum((expected-actual).values())}，额外 {sum((actual-expected).values())}')
    identities = {entry[0]: entry[1] for entry in expected}
    selected = set(identities.values())
    raw = defaultdict(set)
    for record in load_records():
        key = frozenset((record['DDInterID_A'], record['DDInterID_B']))
        if key <= selected:
            raw[key].add(record['Level'])
    inventory = drug_inventory(session)
    baseline = {row['name'] for row in inventory if row['covered']}
    covered = baseline.copy()
    counts = Counter()
    pairs = list(combinations(sorted(identities), 2))
    for (left, right), result in lookup_pairs(session, pairs).items():
        key = frozenset((identities[left], identities[right]))
        if len(key) == 1:
            if result['interaction_status'] != 'same_ingredient' or result['levels']:
                raise ValueError(f'重复成分错误：{left}、{right}')
            counts['same'] += 1
            continue
        if set(result['levels']) != raw[key]:
            raise ValueError(f'分级不一致：{left}、{right}')
        counts[result['match_method']] += 1
        if result['levels']:
            covered.update((left, right))
    print(f'映射一致 {sum(actual.values())}；组合 {len(pairs)}：{dict(counts)}')
    for label, names in [('直接', baseline), ('含成分', covered)]:
        print(f'{label}覆盖 {len(names)}/{len(inventory)} = {len(names)/len(inventory):.4%}')
    print('新增：', '、'.join(sorted(covered - baseline)))


if __name__ == '__main__':
    with driver() as connection, connection.session() as graph:
        evaluate(graph)
