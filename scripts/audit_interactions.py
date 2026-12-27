"""只读审计：直接覆盖、原始分片与待复核的名称候选。"""
import csv
import re
from collections import Counter, defaultdict

from neo4j import GraphDatabase

from build_drug_name_mapping import get_settings, normalize, strip_salt
from ddinter_io import REPO_ROOT, load_mapping, load_records


def driver():
    settings = get_settings()
    return GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))


def drug_inventory(session):
    return session.run('''MATCH (drug:Drug) WHERE coalesce(drug.quality,'') <> 'junk'
        RETURN drug.name AS name, EXISTS { MATCH (drug)-[:INTERACTS_WITH]-(:Drug) } AS covered
        ORDER BY name''').data()


def candidate_key(name):
    base = normalize(name.replace('肠溶胶囊', '胶囊')).removeprefix('硫酸氢')
    return strip_salt('乙酰水杨酸' if base == '阿司匹林' else base)


def classify(inventory, mapping, raw_names):
    candidates = defaultdict(set)
    for english, row in mapping.items():
        if row['cn_name']:
            candidates[candidate_key(row['cn_name'])].add(english)
    for drug in inventory:
        name = drug['name']
        matches = candidates.get(candidate_key(name), set())
        if drug['covered']:
            category = 'direct'
        elif re.search('复方|缓释|控释|注射|滴眼|外用|软膏|吸入|喷雾', name) or len(matches) > 1:
            category = 'special_review'
        elif matches & raw_names:
            category = 'mapping_candidate'
        elif matches:
            category = 'candidate_absent_in_raw'
        else:
            category = 'unresolved'
        yield name, category, '|'.join(sorted(matches))


def main():
    records = load_records()
    raw = {row[key] for row in records for key in ('Drug_A', 'Drug_B')}
    with driver() as connection, connection.session() as session:
        inventory = drug_inventory(session)
    rows = list(classify(inventory, load_mapping(), raw))
    counts = Counter(row[1] for row in rows)
    path = REPO_ROOT / '_tmp' / 'interaction_audit.csv'
    path.parent.mkdir(exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(['drug', 'category', 'review_only'])
        writer.writerows(rows)
    print(f'Drug={len(rows)}, DDInter={len(raw)}, {counts}')
    print(f"直接覆盖率 {counts['direct'] / len(rows):.4%}；候选不计入覆盖。明细：{path}")


if __name__ == '__main__':
    main()
