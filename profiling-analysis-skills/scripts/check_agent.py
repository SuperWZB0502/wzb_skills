"""Local-only regression tests. No model traffic or real CLI installation."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_setup import install, private_bin, resolve_codex
from analysis_evidence import Evidence, source_lines


class CheckAgent(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.skill = self.root / 'SKILL.md'
        self.skill.write_text('[example](references/example.md)\n' + '段落\n'*4200,encoding='utf-8')
        linked = self.root / 'references'
        linked.mkdir()
        (linked/'example.md').write_text('compare first',encoding='utf-8')
        index = {str(number):dict(rank=rank,step='4',event_id=str(number),name='test',kind='compute',
                                  start_us=start,end_us=end) for number,(rank,start,end) in
                 enumerate([(0,2,12),(0,5,18),(1,5,9)])}
        self.evidence = Evidence('',{'events':list(index.values())},index,None,{'example':self.skill})

    def test_compare(self):
        query = dict(query='compare',step=4,start=4,end=14,ranks=[0,1,2])
        result = self.evidence.lookup(query)
        self.assertEqual([row['busy_us'] for row in result['rows']],[10,4,None])
        self.assertFalse(result['complete'])
        for invalid in ([],[0,0],[-1],[True],list(range(33))):
            with self.assertRaises(ValueError):
                self.evidence.lookup(dict(query,ranks=invalid))
        scope = dict(step='4',start=4,end=14,lanes=[[0,'compute'],[1,'compute']])
        packet = self.evidence.initial(dict(messages=['why'],scopes=[scope]))
        self.assertTrue(packet['comparison']['complete'])

    def test_explicit_skill(self):
        result = self.evidence.initial(dict(messages=['/skill example check'],scopes=[]))
        self.assertEqual(result['next_offset'],12000)
        self.assertNotIn('skill_name',self.evidence.initial(dict(messages=['/skill example','next'],scopes=[])))
        self.assertTrue(self.evidence.lookup(dict(query='skill',offset=12000),'example')['requested_skill'])
        query = dict(query='skill',file='references/example.md')
        self.assertEqual(self.evidence.lookup(query,'example')['requested_skill'],'compare first')
        with self.assertRaises(ValueError):
            self.evidence.lookup(query)
        with self.assertRaises(ValueError):
            self.evidence.lookup(dict(query,file='../example.md'),'example')
        self.skill.write_text('[other](references/other.md)',encoding='utf-8')
        (self.root/'references/other.md').symlink_to(self.skill)
        with self.assertRaises(ValueError):
            self.evidence.lookup(dict(query,file='references/other.md'),'example')

    def test_source(self):
        (self.root/'test.py').write_text('def forward():\n    pass\n'+'forward()\n'*7,encoding='utf-8')
        self.assertIn('unavailable',source_lines(None,'forward'))
        self.assertEqual(len(source_lines(self.root,'forward','definition')['matches']),1)
        page = source_lines(self.root,'forward','call')
        self.assertEqual(len(page['matches']),5)
        self.assertEqual(len(source_lines(self.root,'forward','call',page['next_offset'])['matches']),2)

    def test_install(self):
        source = self.root / 'fixture'
        source.write_bytes(b'not executable test data')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        with patch.dict(os.environ,{'HOME':str(self.root),'PATH':''}), patch('agent_setup.compatible') as check:
            for consent,expected in [(False,digest),(True,'0'*64)]:
                with self.assertRaises(ValueError):
                    install(source,expected,consent)
            check.assert_not_called()
            check.return_value = False
            with self.assertRaises(ValueError):
                install(source,digest,True)
            self.assertFalse(private_bin().exists())
            check.return_value = True
            install(source,digest,True)
            self.assertEqual(resolve_codex(),str(private_bin()))
            self.assertEqual(private_bin().stat().st_mode & 0o777,0o700)
            with self.assertRaises(ValueError):
                install(source,digest,True)


if __name__ == '__main__':
    unittest.main()
