"""Exercise the graph UI over synthetic, independently versioned sources."""

import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import graph_ui, knowledge, library


class GraphUiTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = str(Path(self.folder.name) / 'wiki.sqlite3')

    def paper(self, sid, title, problem='', quotes=('温度提升三个点。',), bibliography=()):
        body = '🧪 摘要\n' + '\n'.join(quotes)
        content = body + (('\n\nReferences\n' + '\n'.join(bibliography)) if bibliography else '')
        digest = hashlib.sha256(content.encode()).hexdigest()
        library.put(self.db, sid, 'paper', title, content, digest)
        with library._connection(self.db, write=True) as conn:
            conn.execute('INSERT INTO source_pages(source_id,digest,page,start,end) VALUES(?,?,?,?,?)',
                         (sid, digest, 3, 0, len(content)))
        part = library.read_source(self.db, sid, limit=120000)
        entries = [dict(problem=problem, claim=quote, condition='Same recorded experimental setup', evidence=quote,
                        evidence_start=content.index(quote)) for quote in quotes]
        library.checkpoint(self.db, sid, digest, 0, part['end_offset'], part['receipt'], 'Summary', entries,
                           no_findings_reason=None if entries else 'No relevant findings')
        library.finalize(self.db, sid, digest)
        if bibliography:
            with library._connection(self.db, write=True) as conn:
                conn.execute('DELETE FROM source_references WHERE source_id=? AND digest=?', (sid, digest))
                conn.executemany('INSERT INTO source_references VALUES(?,?,?,?,?,?)', [
                    (sid, digest, ordinal, content.index(raw), content.index(raw) + len(raw), raw)
                    for ordinal, raw in enumerate(bibliography)])
        return digest, content

    def test_hierarchy_pages_and_real_hops(self):
        self.paper('a:中', 'First temperature paper', 'Q with shared evidence', ('温度提升三个点。', '样本在低温环境。'))
        self.paper('b', 'Second temperature paper', 'Q with shared evidence')
        self.paper('c', 'Separate temperature paper', 'Another question', ('结果属于其他话题。',))
        with library._connection(self.db, write=True) as conn:
            conn.execute('INSERT INTO wiki_concepts VALUES(?,?,?,?,?,?)',
                         ('problem', 'q with shared evidence', 'Q with shared evidence', 'Evidence community',
                          'Evidence domain', 'test'))
        graph = graph_ui.hierarchy(self.db, limit=1)
        self.assertEqual(graph['total_sources'], 3)
        self.assertEqual(graph['next_offset'], 1)
        [domain] = graph['nodes']
        self.assertEqual((domain['type'], domain['paper_count']), ('domain', 2))
        expanded = graph_ui.neighbors(self.db, node_id=domain['id'], depth=2, limit=1, offset=1)
        self.assertEqual([node['type'] for node in expanded['nodes']], ['domain', 'problem', 'community'])
        self.assertEqual({edge['type'] for edge in expanded['edges']}, {'member_of', 'subtopic_of'})
        local = graph_ui.neighbors(self.db, node_type='source', name='a:中')
        self.assertEqual({node['type'] for node in local['nodes']}, {'source', 'problem', 'claim'})
        edge = next(edge for edge in local['edges'] if edge['type'] == 'studies')
        self.assertEqual(edge['source'], 'source:a:中')
        self.assertEqual(edge['support_count'], 2)
        two = graph_ui.neighbors(self.db, node_id=local['root_id'], depth=2)
        self.assertIn(edge, two['edges'])
        self.assertIn('source:b', {node['id'] for node in two['nodes']})
        self.assertNotIn('source:c', {node['id'] for node in two['nodes']})
        self.assertEqual(graph_ui.neighbors(self.db, node_type='problem', name='q WITH shared evidence')['root_id'],
                         edge['target'])

    def test_edge_evidence_pins_unicode_offset_physical_page_and_revision(self):
        digest, content = self.paper('one', 'One exact temperature paper', 'Q', ('温度提升三个点。', '样本在低温环境。'))
        edge = next(edge for edge in graph_ui.neighbors(self.db, node_id='source:one')['edges'] if edge['type'] == 'studies')
        first = graph_ui.edge_evidence(self.db, edge['id'], limit=1)
        self.assertEqual((first['total'], first['next_offset']), (2, 1))
        [item] = first['items']
        self.assertEqual((item['digest'], item['ordinal'], item['evidence_state']), (digest, 0, 'current'))
        self.assertEqual((item['evidence_page'], item['evidence_page_verified']), (3, True))
        self.assertEqual(content[item['evidence_start']:item['evidence_end']], item['evidence'])
        second = graph_ui.edge_evidence(self.db, edge['id'], limit=1, offset=1)
        self.assertEqual(second['items'][0]['ordinal'], 1)
        self.assertIsNone(second['next_offset'])

        new_content = '原文替换，提取尚未完成。'
        new_digest = hashlib.sha256(new_content.encode()).hexdigest()
        library.put(self.db, 'one', 'paper', 'One exact temperature paper', new_content, new_digest,
                    expected_digest=digest)
        [archived] = graph_ui.edge_evidence(self.db, edge['id'], limit=1)['items']
        self.assertEqual((archived['digest'], archived['evidence_state']), (digest, 'archived'))
        exact_again = library.read_source(self.db, 'one', digest=archived['digest'], offset=archived['evidence_start'],
                                          limit=len(archived['evidence']), natural=False)
        self.assertEqual(exact_again['content'], archived['evidence'])
        self.paper('one', 'One exact temperature paper', 'New question')
        self.assertTrue(graph_ui.edge_evidence(self.db, edge['id'])['unavailable'])

    def test_citation_direction_and_co_citation_exact_pair(self):
        self.paper('a', 'First Target Paper', 'Q a')
        self.paper('b', 'Second Target Paper', 'Q b')
        first_ref, second_ref = '[1] Author. First Target Paper. 2019.', '[2] Author. Second Target Paper. 2020.'
        digest, _ = self.paper('citing', 'Citing Paper Title', bibliography=(first_ref, second_ref), quotes=())
        graph = graph_ui.neighbors(self.db, node_id='source:a')
        directed = next(edge for edge in graph['edges'] if edge['type'] == 'cites' and edge['target'] == 'source:a')
        self.assertTrue(directed['directed'])
        self.assertEqual((directed['source'], directed['target']), ('source:citing', 'source:a'))
        [original] = graph_ui.edge_evidence(self.db, directed['id'])['items']
        self.assertEqual((original['digest'], original['evidence'], original['cited_source_id']), (digest, first_ref, 'a'))
        shared = next(edge for edge in graph['edges'] if edge['type'] == 'co_cited')
        self.assertFalse(shared['directed'])
        self.assertEqual(shared['support_count'], 1)
        proof = graph_ui.edge_evidence(self.db, shared['id'])
        self.assertEqual(proof['total'], 2)
        self.assertEqual({item['evidence'] for item in proof['items']}, {first_ref, second_ref})
        self.assertEqual({item['source_id'] for item in proof['items']}, {'citing'})

    def test_stale_disagreement_never_uses_new_original_or_strong_status(self):
        digests = {sid: self.paper(sid, f'Paper {sid}', 'Q', (quote,))[0]
                   for sid, quote in [('a', '性能提高二个百分点。'), ('b', '性能降低三个百分点。')]}
        conditions = {field: dict(assessment='match', detail='Exactly the same in both papers')
                      for field in knowledge.CONDITION_LABELS}
        knowledge.save_disagreement(self.db, 'One effect differs', 'comparable_opposite', 'Comparable measurements',
                                    [dict(source_id=sid, digest=digests[sid], ordinal=0, direction=direction)
                                     for sid, direction in [('a', 'positive'), ('b', 'negative')]], conditions=conditions)
        graph = graph_ui.neighbors(self.db, node_id='source:a')
        edge = next(edge for edge in graph['edges'] if edge['type'] == 'disagreement')
        self.assertEqual(edge['status'], 'comparable_opposite')
        revised = '新的研究证据。'
        library.put(self.db, 'a', 'paper', 'Paper a', revised, hashlib.sha256(revised.encode()).hexdigest(),
                    expected_digest=digests['a'])
        archived = graph_ui.edge_evidence(self.db, edge['id'])
        self.assertEqual(archived['edge']['status'], 'needs_review')
        self.assertEqual(archived['items'][0]['evidence_state'], 'archived')
        self.paper('a', 'Paper a', 'Replacement question', ('这是替换后的论文结论。',))
        evidence = graph_ui.edge_evidence(self.db, edge['id'])
        self.assertEqual(evidence['edge']['status'], 'needs_review')
        [old_ref] = [item for item in evidence['items'] if item['source_id'] == 'a']
        self.assertEqual(old_ref['digest'], digests['a'])
        self.assertEqual((old_ref['evidence_state'], old_ref['evidence']), ('unavailable', ''))


if __name__ == '__main__':
    unittest.main()
