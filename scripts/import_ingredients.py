"""同步基线与后台整组核实的成分；默认只检查。"""
import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

from audit_interactions import driver
from ddinter_io import LEVEL_RANK, REPO_ROOT, load_mapping, load_records
from ingredient_governance import OWNER, raw_ingredients, validate_formula

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

REVIEW = REPO_ROOT / 'data' / 'processed' / 'ingredient_review.csv'


def prepare(rows, mapping, records):
    selected = []
    observed = raw_ingredients(records)
    ingredients = {}
    seen = set()
    for row in rows:
        drug = row['drug']
        if not drug or drug in seen:
            raise ValueError(f'药名为空或同一药品有多个独立处方：{drug}')
        seen.add(drug)
        if row['status'] in ('pending', 'rejected'):
            continue
        if row['status'] != 'verified' or ('复方' in drug and not row.get('components')):
            raise ValueError(f'映射或来源冲突：{drug}')
        parts = validate_formula(row, mapping, records, observed=observed) if 'components' in row else [row]
        for part in parts:
            identity, english = part['ddinter_id'], part['english']
            if (not part['source'].strip() or not identity or not part['ingredient']
                    or mapping.get(english, {}).get('cn_name') != part['ingredient']
                    or ingredients.setdefault(identity, english) != english):
                raise ValueError(f'映射或来源冲突：{drug}')
            selected.append(dict(part, status='verified'))
    if not selected:
        raise ValueError('没有可用映射')
    pairs = {}
    for record in records:
        left, right = record['DDInterID_A'], record['DDInterID_B']
        if left in ingredients and right in ingredients and left != right:
            if record['Level'] not in LEVEL_RANK:
                raise ValueError('无法识别的 DDInter 等级')
            key = tuple(sorted((left, right)))
            if pairs.setdefault(key, record['Level']) != record['Level']:
                raise ValueError('DDInter 原始分级冲突')
    for identity, english in ingredients.items():
        if observed[identity] != {english}:
            raise ValueError(f'原始编号与英文名不一致：{identity}')
    return selected, [dict(left=left, right=right, level=level)
                      for (left, right), level in sorted(pairs.items())]


def sync(transaction, rows, pairs, apply):
    check = transaction.run('''UNWIND $rows AS row
        OPTIONAL MATCH (drug:Drug {name:row.drug}) WHERE coalesce(drug.quality,'') <> 'junk'
        WITH row, count(drug) AS total
        OPTIONAL MATCH (ingredient:Ingredient {id:row.ddinter_id})
        WITH row, total, collect(ingredient) AS existing
        WHERE total <> 1 OR size(existing)>1 OR any(item IN existing WHERE
            coalesce(item.name,'') <> row.ingredient OR coalesce(item.name_en,'') <> row.english)
        RETURN row.drug AS conflict''', rows=rows).data()
    if check:
        raise ValueError(f'图谱节点不存在或冲突：{check}')
    if not apply:
        return
    transaction.run('''MATCH ()-[edge:HAS_INGREDIENT|INGREDIENT_DDI]->()
        WHERE edge.owner=$owner DELETE edge''', owner=OWNER).consume()
    mapped = transaction.run('''UNWIND $rows AS row
        MATCH (drug:Drug {name:row.drug}) WHERE coalesce(drug.quality,'') <> 'junk'
        MERGE (ingredient:Ingredient {id:row.ddinter_id})
        ON CREATE SET ingredient.name=row.ingredient, ingredient.name_en=row.english
        CREATE (drug)-[:HAS_INGREDIENT {owner:$owner, status:row.status, source:row.source, formula:row.formula}]->(ingredient)
        RETURN count(*) AS total''', rows=rows, owner=OWNER).single()['total']
    linked = transaction.run('''UNWIND $pairs AS pair
        MATCH (left:Ingredient {id:pair.left}), (right:Ingredient {id:pair.right})
        CREATE (left)-[:INGREDIENT_DDI {owner:$owner, source:'ddinter', level:pair.level}]->(right)
        RETURN count(*) AS total''', pairs=pairs, owner=OWNER).single()['total']
    if mapped != len(rows) or linked != len(pairs):
        raise ValueError('写入数量不一致，回滚')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    mapping, records = load_mapping(), load_records()
    with REVIEW.open(encoding='utf-8-sig', newline='') as source:
        rows, pairs = prepare(csv.DictReader(source), mapping, records)
    from app.ingredient_governance import approved_mapping_rows, mark_governance_synced
    governed = approved_mapping_rows()
    if governed:
        rows, pairs = prepare([*rows, *governed], mapping, records)
    with driver() as connection, connection.session() as session:
        execute = session.execute_write if args.apply else session.execute_read
        execute(sync, rows, pairs, args.apply)
    if args.apply and governed:
        mark_governance_synced(governed)
    print('已同步' if args.apply else '预检通过', len(rows), '个映射，', len(pairs), '条成分相互作用')


if __name__ == '__main__':
    main()
