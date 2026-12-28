"""药品确认一次性、原子保存与并发回归（不需要调用大模型）。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from app.db import SessionLocal
from app.main import app
from app.models import AppUser


class ConfirmationTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.suffix = uuid4().hex
        self.password = uuid4().hex
        self.ids = []
        self.addCleanup(self.cleanup)
        self.headers = [self.register(role) for role in ('a', 'b')]

    def register(self, role):
        response = self.client.post('/auth/register', json=dict(
            username=f'turn_{role}_{self.suffix}', password=self.password, role='user'))
        self.assertEqual(response.status_code, 201)
        self.ids.append(response.json()['user_id'])
        return {'Authorization': 'Bearer ' + response.json()['access_token']}

    def cleanup(self):
        with SessionLocal.begin() as database:
            database.execute(delete(AppUser).where(AppUser.id.in_(self.ids)))
        self.client.close()

    def new_conversation(self):
        response = self.client.post('/conversations', headers=self.headers[0], json={})
        self.assertEqual(response.status_code, 201)
        return response.json()['id']

    def messages(self, identity):
        return self.client.get(f'/conversations/{identity}/messages', headers=self.headers[0]).json()

    def turn_payload(self, question, confirmation=None, content='请确认后查询。', **reply):
        return dict(question=question, confirmation=confirmation,
                    reply=dict(role='assistant', content=content) | reply)

    def prompt(self, identity, original, rewritten, intents):
        clarification = dict(intent='相互作用', **intents)
        response = self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0],
                                    json=self.turn_payload(original, content='请选择具体药品。', rewritten_query=rewritten,
                                                           clarification=clarification))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    def single_prompt(self, identity, original='氯沙坦 + 非布司他', rewritten=None):
        group = dict(term='氯沙坦', start=0, end=3, options=['氯沙坦钾片', '氯沙坦钾氢氯噻嗪片'])
        return self.prompt(identity, original, rewritten or original,
                           dict(drug_groups=[group], drug_candidates=[], entities=['非布司他']))

    def test_confirmation_is_persistent_and_one_time(self):
        identity = self.new_conversation()
        prompt_id = self.single_prompt(identity)
        confirmation = dict(message_id=prompt_id, names=['氯沙坦钾片'])
        question = '氯沙坦钾片 + 非布司他'
        reply = self.turn_payload(question, confirmation, '已查询到结果。', evidence={'nodes': [], 'edges': []})
        saved = self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=reply)
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertIsNone(saved.json()['confirmed_names'])
        rows = self.messages(identity)
        self.assertEqual([row['role'] for row in rows], ['user', 'assistant', 'user', 'assistant'])
        self.assertEqual(rows[1]['id'], prompt_id)
        self.assertEqual(rows[1]['confirmed_names'], ['氯沙坦钾片'])
        self.assertEqual(rows[2]['content'], question)
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=reply).status_code, 409)
        other = self.turn_payload('氯沙坦钾氢氯噻嗪片 + 非布司他', dict(message_id=prompt_id, names=['氯沙坦钾氢氯噻嗪片']))
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=other).status_code, 409)
        self.assertEqual(len(self.messages(identity)), 4)
        histories = self.client.get('/conversations', headers=self.headers[0]).json()
        self.assertEqual(next(row['message_count'] for row in histories if row['id'] == identity), 4)

    def test_invalid_choices_are_atomic_and_owned(self):
        identity = self.new_conversation()
        prompt_id = self.single_prompt(identity)
        confirmation = dict(message_id=prompt_id, names=['氯沙坦钾片'])
        invalid = [
            (self.headers[0], self.turn_payload('氯沙坦钾片 + 非布司他', dict(confirmation, names=['未知药'])), 422),
            (self.headers[0], self.turn_payload('氯沙坦钾片治疗什么', confirmation), 422),
            (self.headers[0], self.turn_payload('氯沙坦钾片 + 非布司他', confirmation, role='user'), 422),
            (self.headers[0], self.turn_payload('氯沙坦钾片 + 非布司他', dict(confirmation, message_id=prompt_id + 999999)), 409),
            (self.headers[0], self.turn_payload('氯沙坦钾片 + 非布司他', dict(confirmation, names=[])), 422),
            (self.headers[0], self.turn_payload('氯沙坦钾片 + 非布司他', dict(confirmation, names=['氯沙坦钾片'] * 2)), 422),
            (self.headers[1], self.turn_payload('氯沙坦钾片 + 非布司他', confirmation), 404),
        ]
        for headers, payload, code in invalid:
            with self.subTest(payload=payload, code=code):
                self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=headers, json=payload).status_code, code)
        rows = self.messages(identity)
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[1]['confirmed_names'])

    def test_skipping_legacy_prompt_closes_without_confirmation(self):
        identity = self.new_conversation()
        url = f'/conversations/{identity}/messages'
        self.client.post(url, headers=self.headers[0], json=dict(role='user', content='氯沙坦 + 非布司他'))
        group = dict(term='氯沙坦', start=0, end=3, options=['氯沙坦钾片', '氯沙坦钾氢氯噻嗪片'])
        clarification = dict(intent='相互作用', entities=['非布司他'], drug_groups=[group], drug_candidates=[])
        saved = self.client.post(f'/conversations/{identity}/messages', headers=self.headers[0],
                                 json=dict(role='assistant', content='请选择', rewritten_query='氯沙坦 + 非布司他',
                                           clarification=clarification))
        self.assertEqual(saved.status_code, 201)
        self.assertIsNone(saved.json()['confirmed_names'])
        new_prompt = self.single_prompt(identity)
        payload = self.turn_payload('氯沙坦钾片 + 非布司他', dict(message_id=saved.json()['id'], names=['氯沙坦钾片']))
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=payload).status_code, 409)
        payload['confirmation']['message_id'] = new_prompt
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=payload).status_code, 201)
        rows = self.messages(identity)
        self.assertEqual(len(rows), 6)
        self.assertIsNone(rows[1]['confirmed_names'])
        self.assertEqual(rows[3]['confirmed_names'], ['氯沙坦钾片'])

    def test_pair_confirmation(self):
        identity = self.new_conversation()
        prompt_id = self.prompt(identity, '这两种药', '这两种药',
                                dict(drug_groups=[], drug_candidates=['甲药片', '乙药片', '丙药片'], entities=[]))
        invalid = self.turn_payload('乙药片和甲药片能一起吃吗？', dict(message_id=prompt_id, names=['甲药片', '乙药片']))
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=invalid).status_code, 422)
        valid = self.turn_payload('丙药片和甲药片能一起吃吗？', dict(message_id=prompt_id, names=['丙药片', '甲药片']))
        self.assertEqual(self.client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=valid).status_code, 201)
        self.assertEqual(self.messages(identity)[1]['confirmed_names'], ['丙药片', '甲药片'])

    def test_concurrent_confirmation_only_once(self):
        identity = self.new_conversation()
        prompt_id = self.single_prompt(identity, '那和非布司他呢？', '氯沙坦 + 非布司他')
        body = self.turn_payload('氯沙坦钾片 + 非布司他', dict(message_id=prompt_id, names=['氯沙坦钾片']))
        def submit(_):
            with TestClient(app) as client:
                return client.post(f'/conversations/{identity}/turns', headers=self.headers[0], json=body).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(submit, range(2)))
        self.assertEqual(codes, [201, 409])
        self.assertEqual(len(self.messages(identity)), 4)


if __name__ == '__main__':
    unittest.main()
