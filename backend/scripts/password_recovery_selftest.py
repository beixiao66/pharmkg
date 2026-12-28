import sys
import unittest
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import delete

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import SessionLocal
from app.main import app
from app.models import AdminAudit, AppUser, PasswordRecoveryCode
from app.security import hash_password, hash_recovery_code, verify_password


class PasswordRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.suffix = uuid4().hex
        self.initial = uuid4().hex
        self.ids = []
        self.addCleanup(self.cleanup)
        with SessionLocal.begin() as db:
            admin = AppUser(username='recovery_admin_' + self.suffix,
                            password_hash=hash_password(self.initial), role='admin')
            member = AppUser(username='recovery_user_' + self.suffix,
                             password_hash=hash_password(self.initial), role='user')
            db.add_all([admin, member])
            db.flush()
            self.admin_id, self.member_id = admin.id, member.id
            self.ids.extend([admin.id, member.id])
        self.admin = self.login('recovery_admin_' + self.suffix)

    def cleanup(self):
        with SessionLocal.begin() as db:
            db.execute(delete(AdminAudit).where(AdminAudit.actor_id.in_(self.ids)))
            db.execute(delete(PasswordRecoveryCode).where(PasswordRecoveryCode.user_id.in_(self.ids)))
            db.execute(delete(AppUser).where(AppUser.id.in_(self.ids)))
        self.client.close()

    def login(self, username, password=None):
        response = self.client.post('/auth/login', json={
            'username': username, 'password': password or self.initial,
        })
        self.assertEqual(response.status_code, 200)
        return {'Authorization': 'Bearer ' + response.json()['access_token']}

    def issue(self):
        response = self.client.post(f'/admin/users/{self.member_id}/recovery-code',
                                    headers=self.admin, json={'reason': '已核验本人身份'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()['recovery_code']

    def test_reset_is_one_time_and_revokes_sessions(self):
        old_token = self.login('recovery_user_' + self.suffix)
        code = self.issue()
        self.assertEqual(len(code), 12)
        self.assertEqual(self.client.get('/auth/me', headers=old_token).status_code, 200)
        new_password = uuid4().hex
        payload = {'username': 'recovery_user_' + self.suffix,
                   'code': code, 'new_password': new_password}
        response = self.client.post('/auth/password-recovery', json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get('/auth/me', headers=old_token).status_code, 401)
        self.assertEqual(self.client.post('/auth/password-recovery', json=payload).status_code, 400)
        self.assertEqual(self.client.post('/auth/login', json={
            'username': payload['username'], 'password': self.initial,
        }).status_code, 401)
        self.assertEqual(self.client.post('/auth/login', json={
            'username': payload['username'], 'password': new_password,
        }).status_code, 200)
        with SessionLocal() as db:
            logs = db.query(AdminAudit).filter_by(actor_id=self.admin_id).all()
            self.assertTrue(logs)
            self.assertTrue(all(code not in log.reason for log in logs))
            code_row = db.query(PasswordRecoveryCode).filter_by(user_id=self.member_id).one()
            self.assertNotEqual(code_row.code_hash, code)
            self.assertEqual(code_row.code_hash, hash_recovery_code(code))

    def test_attempt_limit_reissue_and_admin_protection(self):
        code = self.issue()
        username = 'recovery_user_' + self.suffix
        for _ in range(5):
            response = self.client.post('/auth/password-recovery', json={
                'username': username, 'code': '2' * 12, 'new_password': self.initial,
            })
            self.assertEqual(response.status_code, 400)
        response = self.client.post('/auth/password-recovery', json={
            'username': username, 'code': code, 'new_password': self.initial,
        })
        self.assertEqual(response.status_code, 400)
        replacement = self.issue()
        self.assertNotEqual(code, replacement)
        admin_code = self.client.post(f'/admin/users/{self.admin_id}/recovery-code',
                                      headers=self.admin, json={'reason': '不应允许'})
        self.assertEqual(admin_code.status_code, 403)
        self.assertEqual(self.client.post('/auth/password-recovery', json={
            'username': 'missing_account', 'code': '2' * 12,
            'new_password': self.initial,
        }).status_code, 400)
        with SessionLocal.begin() as db:
            logs = db.query(AdminAudit).filter_by(actor_id=self.admin_id).all()
            self.assertTrue(logs)
            self.assertTrue(all(code not in log.reason for log in logs))

    def test_expired_code_is_rejected(self):
        code = self.issue()
        with SessionLocal.begin() as db:
            recovery = db.query(PasswordRecoveryCode).filter_by(user_id=self.member_id).one()
            recovery.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        response = self.client.post('/auth/password-recovery', json={
            'username': 'recovery_user_' + self.suffix,
            'code': code, 'new_password': uuid4().hex,
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post('/auth/login', json={
            'username': 'recovery_user_' + self.suffix, 'password': self.initial,
        }).status_code, 200)


if __name__ == '__main__':
    unittest.main(verbosity=2)
