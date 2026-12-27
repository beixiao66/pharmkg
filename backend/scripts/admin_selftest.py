import sys
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import SessionLocal
from app.main import app
from app.models import AdminAudit, AppUser
from app.security import hash_password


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

    def test_accounts(self):
        self.assertEqual(self.client.post('/auth/register', json=dict(username='blocked'+self.suffix,
                         password=self.password, role='admin')).status_code, 422)
        member = self.register('user')
        for path in ('/admin/users', '/admin/audit'):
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
