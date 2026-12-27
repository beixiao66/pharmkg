import sys
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import SessionLocal
from app.main import app
from app.models import AdminAudit, AppUser
from app.security import hash_password
from app import operations


class AdminTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.suffix = uuid4().hex
        self.password = uuid4().hex
        self.ids = []
        self.addCleanup(self.cleanup)
        with SessionLocal.begin() as db:
            actor = AppUser(username='admin_'+self.suffix, password_hash=hash_password(self.password), role='admin')
            db.add(actor)
            db.flush()
            self.ids.append(actor.id)
        self.admin = self.login(actor.username)

    def cleanup(self):
        with SessionLocal.begin() as db:
            db.execute(delete(AdminAudit).where(AdminAudit.actor_id.in_(self.ids)))
            db.execute(delete(AppUser).where(AppUser.id.in_(self.ids)))
        self.client.close()

    def login(self, name):
        response = self.client.post('/auth/login', json={'username': name, 'password': self.password})
        self.assertEqual(response.status_code, 200)
        return {'Authorization': 'Bearer ' + response.json()['access_token']}

    def register(self, role):
        response = self.client.post('/auth/register', json=dict(username=role+self.suffix,
                                    password=self.password, role=role, hospital='演示医院'))
        self.assertEqual(response.status_code, 201)
        self.ids.append(response.json()['user_id'])
        return {'Authorization': 'Bearer ' + response.json()['access_token']}

    def test_doctor(self):
        doctor = self.register('doctor')
        path = f'/admin/doctors/{self.ids[-1]}/review'
        decision = dict(status='approved', reason='已线下核实')
        self.assertEqual(self.client.post(path, headers=doctor, json=decision).status_code, 403)
        self.assertEqual(self.client.get('/auth/me', headers=doctor).json()['doctor_status'], 'pending')
        self.assert_denied(doctor)
        self.assert_denied(self.admin)
        self.assertEqual(self.client.post(path, headers=self.admin, json=decision).status_code, 200)
        self.assertEqual(self.client.post(path, headers=self.admin, json=decision).status_code, 409)
        self.assertEqual(self.client.get('/consultations', headers=doctor).status_code, 200)
        self.client.patch(f'/admin/users/{self.ids[-1]}/activation', headers=self.admin,
                          json=dict(active=False, reason='停用测试'))
        self.assert_denied(doctor, 401)

    def test_rejected(self):
        doctor = self.register('doctor')
        response = self.client.post(f'/admin/doctors/{self.ids[-1]}/review', headers=self.admin,
                                    json=dict(status='rejected', reason='请核实医院'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/auth/me', headers=doctor).json()['review_reason'], '请核实医院')
        self.assert_denied(doctor)

    def assert_denied(self, headers, code=403):
        for route in ('', '/1/messages'):
            self.assertEqual(self.client.get('/consultations'+route, headers=headers).status_code, code)
        for route in ('accept', 'messages', 'read?through=1', 'close'):
            self.assertEqual(self.client.post('/consultations/1/'+route, headers=headers,
                                              json={'content': '测试'}).status_code, code)
        with self.client.websocket_connect('/consultations/events') as socket:
            socket.send_text(headers['Authorization'].split()[1])
            self.assertEqual(socket.receive()['code'], 4401)

    def test_overview(self):
        member = self.register('user')
        self.assertEqual(self.client.post('/ask/reload-index', headers=member).status_code, 403)
        self.assertEqual(self.client.post('/ask/reload-index', headers=self.admin).status_code, 200)
        with patch('app.operations.GraphDatabase.driver', side_effect=RuntimeError('offline')):
            result = self.client.get('/admin/overview', headers=self.admin)
            self.assertEqual(result.status_code, 200)
            self.assertIsNone(result.json()['coverage'])
            self.assertNotIn('offline', result.text)
        with SessionLocal() as database:
            @contextmanager
            def transaction():
                yield database
                database.flush()
            with patch('app.operations.SessionLocal.begin', transaction), patch('app.operations.coverage', return_value=None):
                database.execute(text('CREATE TEMP TABLE ask_metric (LIKE public.ask_metric INCLUDING DEFAULTS) ON COMMIT DROP'))
                before = operations.overview(database, 1)
                self.assertIsNone(before['success_rate'])
                for step in ('ok', '澄清', '无实体', '领域拒答', '执行失败', None):
                    operations.record_ask(step, 150, dict(llm_calls=2, failed_stage='query' if step else '私有内容'))
                result = operations.overview(database, 1)
                self.assertEqual(result['success_rate'], 16.67)
                self.assertEqual(result['llm_calls'], 12)
                self.assertEqual(result['average_ms'], 150)
                self.assertEqual(result['failures'], {'query': 1, 'other': 1})
                database.rollback()
        with patch('app.operations.SessionLocal.begin', side_effect=RuntimeError('offline')):
            operations.record_ask('ok', 12, {})

    def test_accounts(self):
        self.assertEqual(self.client.post('/auth/register', json=dict(username='blocked'+self.suffix,
                         password=self.password, role='admin')).status_code, 422)
        member = self.register('user')
        for path in ('/admin/users', '/admin/audit', '/admin/overview', '/admin/doctors'):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers=member).status_code, 403)
        rows = self.client.get('/admin/users', headers=self.admin,
                               params=dict(keyword=self.suffix, role='user')).json()['items']
        self.assertEqual(len(rows), 1)
        self.assertFalse({'password_hash', 'allergy_history', 'population_tags'} & rows[0].keys())
        def change(identity, active, headers):
            return self.client.patch(f'/admin/users/{identity}/activation', headers=headers,
                                     json=dict(active=active, reason='回归测试')).status_code
        self.assertEqual(change(self.ids[0], False, self.admin), 403)
        self.assertEqual(change(self.ids[1], False, member), 403)
        self.assertEqual(change(self.ids[1], False, self.admin), 200)
        self.assertEqual(self.client.get('/auth/me', headers=member).status_code, 401)
        self.assertEqual(self.client.post('/auth/login', json=dict(username='user'+self.suffix,
                         password=self.password)).status_code, 403)
        self.assertEqual(change(self.ids[1], True, self.admin), 200)
        self.assertEqual(self.client.get('/auth/me', headers=member).status_code, 401)
        self.login('user'+self.suffix)
        logs = self.client.get('/admin/audit', headers=self.admin).json()['items']
        self.assertEqual([row['action'] for row in logs if row['actor_id'] == self.ids[0]], ['启用账号', '停用账号'])


if __name__ == '__main__':
    unittest.main()
