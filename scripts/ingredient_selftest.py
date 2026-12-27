import csv
import unittest

from import_ingredients import REVIEW, load_mapping, load_records, prepare
from app.interaction_lookup import resolve_pair


class MappingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with REVIEW.open(encoding='utf-8-sig') as source:
            cls.rows = list(csv.DictReader(source))
        cls.mapping = load_mapping()
        cls.records = load_records()

    def test_selected(self):
        rows, pairs = prepare(self.rows, self.mapping, self.records)
        self.assertNotIn('复方乙酰水杨酸片', {row['drug'] for row in rows})
        self.assertIn(dict(left='DDInter20', right='DDInter413', level='Moderate'), pairs)
        self.assertEqual(len(pairs), len({tuple(pair.values()) for pair in pairs}))

    def test_conflicts(self):
        for changes in [dict(ddinter_id='DDInter676'), dict(source=''), dict(drug='复方阿司匹林')]:
            with self.assertRaises(ValueError):
                prepare([{**self.rows[0], **changes}], self.mapping, self.records)
        with self.assertRaises(ValueError):
            prepare(self.rows + [self.rows[0]], self.mapping, self.records)

    def test_multiple_levels_and_ambiguous_mapping(self):
        first = dict(id='1', name='成分甲')
        second = dict(id='2', name='成分乙')
        row = dict(drug_a='甲片', drug_b='乙片', direct=[], left_direct=False, right_direct=False,
                   first=[first], second=[second], covered_ids=['1', '2'],
                   indirect=[dict(level=level, source='ddinter') for level in ('Minor', 'Major', 'Unknown')])
        result = resolve_pair(row)
        self.assertEqual(result['levels'], ['Major', 'Minor', 'Unknown'])
        self.assertIn('分级不一致', result['note'])
        result = resolve_pair(dict(row, first=[first, second]))
        self.assertEqual(result['interaction_status'], 'mapping_conflict')
        self.assertFalse(result['levels'])


if __name__ == '__main__':
    unittest.main()
