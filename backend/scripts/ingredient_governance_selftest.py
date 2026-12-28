"""成分治理接口回归与增量同步纯规则测试；不写入真实 Neo4j。"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for path in (BACKEND, ROOT / 'scripts'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
from app.db import SessionLocal
from app.ingredient_governance import EvidenceUnavailable, GraphUnavailable
from app.main import app
from app.models import AdminAudit, AppUser, IngredientReview
from app.security import hash_password
from ddinter_io import load_mapping, load_records
from ingredient_governance import MappingError, sync_approved, validate_mapping


class Result:
    def __init__(self, rows=None, one=None):
        self.rows, self.one = rows, one

    def data(self):
        return deepcopy(self.rows or [])

    def single(self):
        return self.one

    def consume(self):
        return self


class Graph:
    """只模拟 sync_approved 使用的受控读写，并记录所有写操作。"""
    def __init__(self, conflict=False, drugs=1, nodes=None):
        self.nodes = deepcopy(nodes or [])
        self.drugs, self.conflict = drugs, conflict
        self.edges = [('DDInter21', 'DDInter22', 'Minor')] if conflict else []
        self.links, self.writes = [], []
        self.formulas = {}

    def run(self, query, **params):
        if 'RETURN count(DISTINCT drug) AS total' in query:
            links = [dict(owner='pharmkg-ingredient-v1', source=source, status='verified', id=identity, formula=self.formulas.get(drug))
                     for drug, identity, source in self.links if drug == params['drug']]
            return Result(one={'total': self.drugs, 'links': links})
        if 'RETURN ingredient.id AS id' in query:
            return Result(rows=self.nodes)
        if 'RETURN left.id AS left' in query:
            return Result(rows=[dict(left=a, right=b, level=level) for a, b, level in self.edges
                                if a < b and a in params['known'] and b in params['known']])
        self.writes.append((query, params))
        if query.startswith('MERGE (ingredient:Ingredient'):
            if not any(node['id'] == params['id'] for node in self.nodes):
                self.nodes.append(dict(id=params['id'], name=params['name'], name_en=params['english']))
        elif 'MERGE (drug)-[link:HAS_INGREDIENT' in query:
            link = (params['drug'], params['id'], params['source'])
            if link not in self.links:
                self.links.append(link)
            self.formulas[params['drug']] = params['formula']
            return Result(one={'total': 1})
        elif 'MERGE (left)-[:INGREDIENT_DDI' in query:
            for pair in params['pairs']:
                self.edges.append((pair['left'], pair['right'], pair['level']))
            return Result(one={'total': len(params['pairs'])})
        return Result()


class GovernanceTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.suffix = uuid4().hex
        self.password = uuid4().hex
        self.ids = []
        self.graph = MagicMock()
        self.evidence_patch = patch('app.ingredient_governance.load_evidence')
        self.evidence = self.evidence_patch.start()
        self.addCleanup(self.evidence_patch.stop)
        self.evidence.return_value = (deepcopy(self.mapping), self.records)
        graph_patch = patch('app.routers.ingredient_review.write_to_graph', self.graph)
        graph_patch.start()
        self.addCleanup(graph_patch.stop)
        self.addCleanup(self.cleanup)
        with SessionLocal.begin() as db:
            self.actor = AppUser(username='admin_' + self.suffix, password_hash=hash_password(self.password), role='admin')
            db.add(self.actor)
            db.flush()
            self.ids.append(self.actor.id)
        self.admin = self.client.post('/auth/login', json=dict(username=self.actor.username, password=self.password)).json()['access_token']
        self.headers = {'Authorization': 'Bearer ' + self.admin}

    mapping = {'Testine': {'cn_name': '试验成分'}, 'Otherine': {'cn_name': '对照成分'}, 'Thirdine': {'cn_name': '第三成分'}}
    records = [dict(DDInterID_A='DDInter21', Drug_A='Testine', DDInterID_B='DDInter22', Drug_B='Otherine', Level='Major'),
               dict(DDInterID_A='DDInter23', Drug_A='Thirdine', DDInterID_B='DDInter21', Drug_B='Testine', Level='Moderate'),
               dict(DDInterID_A='DDInter22', Drug_A='Otherine', DDInterID_B='DDInter23', Drug_B='Thirdine', Level='Minor')]

    def cleanup(self):
        with SessionLocal.begin() as db:
            db.execute(delete(IngredientReview).where(IngredientReview.proposed_by.in_(self.ids)))
            db.execute(delete(AdminAudit).where(AdminAudit.actor_id.in_(self.ids)))
            db.execute(delete(AppUser).where(AppUser.id.in_(self.ids)))
        self.client.close()

    def member(self):
        response = self.client.post('/auth/register', json=dict(username='member_' + self.suffix, password=self.password, role='user'))
        self.assertEqual(response.status_code, 201)
        self.ids.append(response.json()['user_id'])
        return {'Authorization': 'Bearer ' + response.json()['access_token']}

    def proposal(self, name, **changes):
        return dict(drug=name, ingredient='试验成分', english='Testine', ddinter_id='DDInter21',
                    source='https://example.org/monograph#ingredient', reason='核对说明书与原始编号') | changes

    def propose(self, name, **changes):
        self.evidence.return_value[0]['Testine']['cn_name'] = name
        return self.client.post('/admin/ingredients', headers=self.headers,
                                json=self.proposal(name, ingredient=name) | changes)

    def test_a_permissions_and_seed(self):
        self.assertEqual(self.client.get('/admin/ingredients', headers=self.headers).status_code, 200)
        member = self.member()
        for headers in ({}, member):
            expected = 401 if not headers else 403
            for method, path, payload in [('GET', '/admin/ingredients', None), ('POST', '/admin/ingredients', self.proposal('未授权药')),
                                          ('POST', '/admin/ingredients/1/review', dict(status='approved', reason='越权审核')),
                                          ('POST', '/admin/ingredients/1/sync', dict(reason='越权同步'))]:
                response = self.client.request(method, path, headers=headers, json=payload)
                self.assertEqual(response.status_code, expected, (path, response.text))
        self.graph.assert_not_called()

    def test_b_proposal_validation(self):
        for changes in [dict(ddinter_id='DDInter999999'), dict(ingredient='错误中文名'), dict(ddinter_id='DDInter23'),
                        dict(drug='复方试验药'), dict(english='Otherine')]:
            with self.subTest(changes=changes):
                response = self.propose('候选_' + self.suffix, **changes)
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.propose('阿司匹林片').status_code, 409)
        valid = self.propose('候选_' + self.suffix)
        self.assertEqual(valid.status_code, 200, valid.text)
        self.assertEqual((valid.json()['status'], valid.json()['sync_status']), ('pending', 'not_synced'))
        self.assertEqual(self.propose('候选_' + self.suffix).status_code, 409)
        self.graph.assert_not_called()

    def test_c_approve_reject_and_audit(self):
        first = self.propose('候选甲_' + self.suffix).json()
        rejected = self.propose('候选乙_' + self.suffix).json()
        response = self.client.post(f"/admin/ingredients/{rejected['id']}/review", headers=self.headers,
                                    json=dict(status='rejected', reason='证据不足'))
        self.assertEqual(response.json()['status'], 'rejected')
        self.graph.assert_not_called()
        self.assertEqual(self.client.post(f"/admin/ingredients/{rejected['id']}/sync", headers=self.headers,
                                          json=dict(reason='尝试同步')).status_code, 409)
        self.evidence.return_value[0]['Testine']['cn_name'] = first['ingredient']
        self.assertEqual(self.client.post(f"/admin/ingredients/{first['id']}/review", headers=self.headers,
                                          json=dict(status='approved', reason='证据和原文一致')).json()['sync_status'], 'synced')
        self.assertEqual(self.graph.call_count, 2)
        self.assertEqual(self.graph.call_args_list[0].kwargs, {'apply': False})
        self.assertEqual(self.graph.call_args.args[0]['drug'], first['drug'])
        self.assertEqual(self.client.post(f"/admin/ingredients/{first['id']}/review", headers=self.headers,
                                          json=dict(status='rejected', reason='重复决定')).status_code, 409)
        with SessionLocal() as db:
            actions = list(db.scalars(select(AdminAudit.action).where(AdminAudit.actor_id == self.actor.id)))
        for action in ('新增成分候选', '批准成分映射', '驳回成分映射', '同步成分到图谱'):
            self.assertIn(action, actions)
        self.assertEqual(self.graph.call_count, 2)

    def test_d_incomplete_and_unavailable(self):
        with SessionLocal.begin() as db:
            row = IngredientReview(drug='不完整_' + self.suffix, status='pending', proposed_by=self.actor.id)
            db.add(row)
            db.flush()
            identity = row.id
        locked = self.client.post(f'/admin/ingredients/{identity}/review', headers=self.headers,
                                  json=dict(status='approved', reason='试图通过不完整记录'))
        self.assertEqual(locked.status_code, 422)
        self.graph.assert_not_called()
        self.evidence.side_effect = EvidenceUnavailable('本地 DDInter 原始数据缺失')
        response = self.client.post('/admin/ingredients', headers=self.headers, json=self.proposal('数据缺失_' + self.suffix))
        self.assertEqual(response.status_code, 503)
        self.evidence.side_effect = None
        with SessionLocal() as db:
            self.assertEqual(db.get(IngredientReview, identity).status, 'pending')

    def test_e_sync_failure_retry_idempotent(self):
        row = self.propose('候选丙_' + self.suffix).json()
        self.graph.side_effect = [None, GraphUnavailable('图谱同步失败，请检查 Neo4j 连接后重试；批准记录已保留')]
        response = self.client.post(f"/admin/ingredients/{row['id']}/review", headers=self.headers,
                                    json=dict(status='approved', reason='来源明确，允许重试同步'))
        self.assertEqual((response.status_code, response.json()['status'], response.json()['sync_status']),
                         (200, 'approved', 'failed'))
        self.assertIn('批准记录已保留', response.json()['sync_error'])
        self.graph.side_effect = None
        response = self.client.post(f"/admin/ingredients/{row['id']}/sync", headers=self.headers, json=dict(reason='恢复连接后重试'))
        self.assertEqual(response.json()['sync_status'], 'synced')
        self.assertIsNone(response.json()['sync_error'])
        calls = self.graph.call_count
        self.assertEqual(self.client.post(f"/admin/ingredients/{row['id']}/sync", headers=self.headers,
                                          json=dict(reason='重复同步')).status_code, 200)
        self.assertEqual(self.graph.call_count, calls)
        with SessionLocal() as db:
            actions = list(db.scalars(select(AdminAudit.action).where(AdminAudit.actor_id == self.actor.id)))
        self.assertIn('成分同步失败', actions)
        self.assertIn('同步成分到图谱', actions)

    def test_f_real_ddinter_rules(self):
        mapping, records = load_mapping(), load_records()
        self.evidence.return_value = (mapping, records)
        row = self.proposal('阿司匹林片', ingredient='乙酰水杨酸', english='Acetylsalicylic acid', ddinter_id='DDInter20')
        clean = validate_mapping(row, mapping, records)
        self.assertEqual(clean['ddinter_id'], 'DDInter20')
        for changes in [dict(ddinter_id='DDInter676'), dict(english='Clopidogrel'), dict(source=''),
                        dict(drug='布洛芬片'), dict(source='无来源')]:
            with self.assertRaises(MappingError):
                validate_mapping(row | changes, mapping, records)

    def test_g_incremental_graph_transaction(self):
        mapping, records = self.mapping, self.records
        graph = Graph(nodes=[dict(id='DDInter22', name='对照成分', name_en='Otherine')])
        first = self.proposal('试验成分', ingredient='试验成分')
        second = self.proposal('第三成分', ingredient='第三成分', english='Thirdine', ddinter_id='DDInter23')
        sync_approved(graph, first, mapping, records, False)
        self.assertEqual(graph.writes, [])
        sync_approved(graph, first, mapping, records)
        self.assertEqual(len(graph.nodes), 2)
        self.assertEqual(graph.links, [('试验成分', 'DDInter21', first['source'])])
        self.assertEqual(set(graph.edges), {('DDInter21', 'DDInter22', 'Major')})
        before_edges = list(graph.edges)
        sync_approved(graph, first, mapping, records)
        self.assertEqual(len(graph.nodes), 2)
        self.assertEqual(graph.edges, before_edges)
        self.assertEqual(len(graph.links), 1)
        sync_approved(graph, second, mapping, records)
        self.assertEqual(len(graph.links), 2)
        self.assertEqual(set(graph.edges), set(before_edges) | {('DDInter21', 'DDInter23', 'Moderate'), ('DDInter22', 'DDInter23', 'Minor')})
        self.assertFalse(any('DELETE' in query for query, _ in graph.writes))
        with self.assertRaises(MappingError):
            sync_approved(graph, first | {'source': 'https://example.org/other'}, mapping, records)

        existing = [dict(id='DDInter22', name='对照成分', name_en='Otherine'), dict(id='DDInter23', name='第三成分', name_en='Thirdine')]
        for graph, changes in [(Graph(conflict=True, nodes=existing), {}), (Graph(drugs=0), {}), (Graph(nodes=[dict(id='DDInter21', name='冲突', name_en='Wrong')]), {})]:
            with self.assertRaises(MappingError):
                sync_approved(graph, first | changes, mapping, records)
            self.assertEqual(graph.writes, [], '校验失败时不得执行任何图写入')
        conflicting = records + [records[0] | {'Level': 'Minor'}]
        with self.assertRaises(MappingError):
            sync_approved(Graph(), first, mapping, conflicting)

    def test_h_formula_draft_edit_and_versions(self):
        drug = '复方试验成分片' + self.suffix
        draft = dict(drug=drug, status='draft', components=[dict(ingredient='试验成分', english='', ddinter_id='')],
                     source='暂未查證', reason='', complete=False)
        response = self.client.post('/admin/ingredients', headers=self.headers, json=draft)
        self.assertEqual(response.status_code, 200, response.text)
        row = response.json()
        self.assertEqual((row['status'], row['revision'], row['complete']), ('draft', 1, False))
        self.graph.assert_not_called()
        complete = dict(drug=drug, status='pending', source='https://example.org/formula-label', reason='按本制剂说明书逐项核对',
                        complete=True, revision=1, components=[
                            dict(ingredient='试验成分', english='Testine', ddinter_id='DDInter21'),
                            dict(ingredient='对照成分', english='Otherine', ddinter_id='DDInter22')])
        invalid = self.client.put(f"/admin/ingredients/{row['id']}", headers=self.headers, json=complete | {'complete': False})
        self.assertEqual(invalid.status_code, 422)
        invalid = self.client.put(f"/admin/ingredients/{row['id']}", headers=self.headers,
                                  json=complete | {'components': complete['components'] + [complete['components'][0]]})
        self.assertEqual(invalid.status_code, 422)
        updated = self.client.put(f"/admin/ingredients/{row['id']}", headers=self.headers, json=complete)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual((updated.json()['status'], updated.json()['revision'], len(updated.json()['components'])), ('pending', 2, 2))
        self.assertIsNone(updated.json()['ingredient'])
        review = dict(status='approved', reason='复核两项成分后批准')
        self.assertEqual(self.client.post(f"/admin/ingredients/{row['id']}/review", headers=self.headers,
                                          json=review | {'revision': 1}).status_code, 409)
        self.graph.assert_not_called()
        approved = self.client.post(f"/admin/ingredients/{row['id']}/review", headers=self.headers,
                                    json=review | {'revision': 2})
        self.assertEqual((approved.status_code, approved.json()['status'], approved.json()['revision']), (200, 'approved', 3))
        self.assertEqual(len(self.graph.call_args.args[0]['components']), 2)
        self.assertEqual(self.client.put(f"/admin/ingredients/{row['id']}", headers=self.headers,
                                         json=complete | {'revision': 3}).status_code, 409)
        self.assertEqual(self.client.post('/admin/ingredients', headers=self.headers, json=complete | {'revision': 1}).status_code, 409)

    def test_formula_transaction_and_rebuild(self):
        from import_ingredients import prepare
        formula = dict(drug='复方试验成分片', source='https://example.org/label', complete=True,
                       status='verified', components=[
                           dict(ingredient='试验成分', english='Testine', ddinter_id='DDInter21'),
                           dict(ingredient='对照成分', english='Otherine', ddinter_id='DDInter22')])
        graph = Graph(nodes=[dict(id='DDInter23', name='第三成分', name_en='Thirdine')])
        sync_approved(graph, formula, self.mapping, self.records, False)
        self.assertFalse(graph.writes)
        for attempt in range(2):
            sync_approved(graph, formula, self.mapping, self.records)
            self.assertEqual(len(graph.links), 2)
            self.assertEqual(len(graph.edges), 3)
        rows, pairs = prepare([formula], self.mapping, self.records)
        self.assertEqual(len(rows), 2)
        self.assertEqual({part['formula'] for part in rows}, {graph.formulas[formula['drug']]})
        self.assertEqual(pairs, [dict(left='DDInter21', right='DDInter22', level='Major')])
        graph.links.pop()
        with self.assertRaises(MappingError):
            sync_approved(graph, formula, self.mapping, self.records)


if __name__ == '__main__':
    unittest.main()
