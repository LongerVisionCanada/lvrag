#!/usr/bin/env python3
import unittest
from lvrag_xiaozhi import ContractError, build_instruction, fallback_instruction


def evidence(id):
    return dict(knowledge_id=id, claim='史料主张', quote='史料引文', source_layer='正史', evidence_limitation='证据有限', related_annotations=[])


class AdapterTest(unittest.TestCase):
    def test_guangong(self):
        prompt, ids = build_instruction('guangong', dict(ip_id='guangong', status='evidence_found', evidence=[evidence('GG-ATOM-0010')]))
        self.assertEqual(ids, ['GG-ATOM-0010'])
        self.assertIn('关公', prompt)

    def test_zhugeliang(self):
        prompt, ids = build_instruction('zhugeliang', dict(ip_id='zhugeliang', status='evidence_found', evidence=[evidence('ZGL-ATOM-0005')]))
        self.assertEqual(ids, ['ZGL-ATOM-0005'])
        self.assertIn('诸葛亮', prompt)

    def test_insufficient(self):
        prompt, ids = build_instruction('zhugeliang', dict(ip_id='zhugeliang', status='insufficient_evidence', evidence=[]))
        self.assertEqual(ids, [])
        self.assertIn('证据不足', prompt)

    def test_role_mismatch(self):
        with self.assertRaises(ContractError):
            build_instruction('guangong', dict(ip_id='zhugeliang', status='evidence_found', evidence=[evidence('ZGL-ATOM-0001')]))

    def test_bad_id(self):
        with self.assertRaises(ContractError):
            build_instruction('zhugeliang', dict(ip_id='zhugeliang', status='evidence_found', evidence=[evidence('GG-ATOM-0001')]))

    def test_contradiction(self):
        with self.assertRaises(ContractError):
            build_instruction('zhugeliang', dict(ip_id='zhugeliang', status='insufficient_evidence', evidence=[evidence('ZGL-ATOM-0001')]))

    def test_duplicate_id(self):
        with self.assertRaises(ContractError):
            build_instruction('guangong', dict(ip_id='guangong', status='evidence_found', evidence=[evidence('GG-ATOM-0001'), evidence('GG-ATOM-0001')]))

    def test_fallback(self):
        self.assertIn('无法核验', fallback_instruction('zhugeliang'))

if __name__ == '__main__':
    unittest.main()
