import tempfile
import unittest
from pathlib import Path

from store import knowledge, library
from worker import dispatch


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='research-wiki-knowledge-')
        self.addCleanup(self.directory.cleanup)
        self.db = str(Path(self.directory.name) / 'wiki.sqlite3')

    def publish(self, source_id, problem, method, evidence, *, kind='paper', direction='unclear'):
        imported = dispatch({'db': self.db, 'action': 'import', 'args': {
            'source_id': source_id, 'kind': kind, 'title': source_id, 'content': evidence,
        }})
        digest = imported['digest']
        part = library.read_source(self.db, source_id)
        library.checkpoint(self.db, source_id, digest, 0, part['end_offset'], part['receipt'], 'Research result summary', [{
            'problem': problem, 'method': method, 'claim': f'{direction} result',
            'condition': 'The same retrieval budget on the same benchmark.', 'evidence': evidence,
        }])
        library.finalize(self.db, source_id, digest)
        return {'source_id': source_id, 'digest': digest, 'ordinal': 0, 'direction': direction}

    def test_existing_entries_are_grouped_and_restored_without_reextracting(self):
        self.publish('paper-a', '记忆检索', '向量检索', 'First report with exact evidence.')
        self.publish('paper-b', 'Memory Retrieval', 'Vector Search', 'Second report with exact evidence.')
        self.assertEqual(library.compare(self.db, '记忆检索')['source_count'], 1)

        knowledge.add_alias(self.db, 'problem', 'Memory Retrieval', '记忆检索')
        knowledge.add_alias(self.db, 'method', 'Vector Search', '向量检索')
        self.assertEqual(library.compare(self.db, 'Memory Retrieval', '向量检索')['source_count'], 2)
        self.assertEqual(library.page(self.db, 'problem', '记忆检索')['entry_count'], 2)
        self.assertEqual(library.page(self.db, 'method', 'Vector Search')['entry_count'], 2)
        graph = library.graph(self.db)
        self.assertEqual([node['label'] for node in graph['nodes'] if node['type'] == 'problem'], ['记忆检索'])
        self.assertEqual([node['label'] for node in graph['nodes'] if node['type'] == 'method'], ['向量检索'])

        self.assertTrue(knowledge.remove_alias(self.db, 'problem', 'memory retrieval')['removed'])
        self.assertEqual(library.compare(self.db, '记忆检索')['source_count'], 1)
        self.assertEqual(library.compare(self.db, 'Memory Retrieval')['source_count'], 1)

    def test_namespace_cycle_and_ambiguous_reassignment(self):
        self.publish('source', '记忆检索', '向量检索', 'One source.')
        with self.assertRaisesRegex(ValueError, 'cross-type'):
            knowledge.add_alias(self.db, 'problem', '向量检索', '记忆检索')
        knowledge.add_alias(self.db, 'problem', 'Memory Retrieval', '记忆检索')
        self.assertFalse(knowledge.add_alias(self.db, 'problem', 'memory retrieval', '记忆检索')['changed'])
        knowledge.add_alias(self.db, 'problem', 'Retrieval Memory', 'Memory Retrieval')
        with self.assertRaisesRegex(ValueError, 'alias cycle'):
            knowledge.add_alias(self.db, 'problem', '记忆检索', 'Retrieval Memory')
        with self.assertRaisesRegex(ValueError, 'different target'):
            knowledge.add_alias(self.db, 'problem', 'Memory Retrieval', '长期记忆')
        listed = knowledge.list_aliases(self.db, 'problem', limit=1)
        self.assertEqual(listed['aliases'][0]['canonical'], '记忆检索')
        self.assertEqual(listed['next_offset'], 1)

    def test_vocabulary_ranks_distinct_published_sources_and_includes_registered_aliases(self):
        self.assertEqual(knowledge.vocabulary(self.db), {'problems': [], 'methods': [], 'truncated': False})
        self.assertFalse(Path(self.db).exists())
        self.publish('paper-a', '记忆检索', '向量检索', 'First report with exact evidence.')
        self.publish('paper-b', 'Memory Retrieval', 'Vector Search', 'Second report with exact evidence.')
        self.publish('paper-c', 'Agent tools', 'Tool protocols', 'Third report with exact evidence.')
        knowledge.add_alias(self.db, 'problem', 'Memory Retrieval', '记忆检索')
        knowledge.add_alias(self.db, 'method', 'Vector Search', '向量检索')
        knowledge.add_alias(self.db, 'method', 'Adaptive Routing', '自适应分流')

        limited = knowledge.vocabulary(self.db, limit=1)
        self.assertTrue(limited['truncated'])
        self.assertEqual(limited['problems'], [{'canonical': '记忆检索', 'canonical_key': '记忆检索',
                                              'source_count': 2, 'aliases': ['Memory Retrieval']}])
        self.assertEqual(limited['methods'][0]['canonical'], '向量检索')
        self.assertEqual(limited['methods'][0]['aliases'], ['Vector Search'])
        full = knowledge.vocabulary(self.db)
        self.assertFalse(full['truncated'])
        self.assertEqual(full['methods'][-1], {'canonical': '自适应分流', 'canonical_key': '自适应分流',
                                              'source_count': 0, 'aliases': ['Adaptive Routing']})

    def test_disagreement_has_exact_evidence_and_expires_after_source_changes(self):
        pos = self.publish('paper-a', 'memory retrieval', 'vector search', 'Reported an improvement of 10 points.', direction='positive')
        neg = self.publish('paper-b', 'memory retrieval', 'vector search', 'Reported a reduction of 10 points.', direction='negative')
        conditions = {key: {'assessment': 'match', 'detail': detail} for key, detail in {
            'dataset_or_task': 'Benchmark A', 'metric': 'Successful tasks out of 100',
            'baseline': 'No-memory baseline', 'budget': '30 steps',
        }.items()}
        mismatched = {**conditions, 'metric': {'assessment': 'different', 'detail': 'The second result uses time.'}}
        with self.assertRaisesRegex(ValueError, 'explicit matched'):
            knowledge.save_disagreement(self.db, 'Retrieval evidence', 'comparable_opposite',
                                         'The measurement does not match.', [pos, neg], conditions=mismatched)
        saved = knowledge.save_disagreement(self.db, 'Retrieval evidence', 'comparable_opposite',
                                             'Compare the same benchmark and budget.', [pos, neg], conditions=conditions)
        ident = saved['disagreement_id']
        self.assertFalse(saved['stale'])
        self.assertEqual(saved['entries'][1]['entry']['evidence'], 'Reported a reduction of 10 points.')
        self.assertIn('Reported a reduction of 10 points.', saved['markdown'])
        self.assertEqual(knowledge.list_disagreements(self.db, 'retrieval')['disagreements'][0]['disagreement_id'], ident)
        repeat = knowledge.save_disagreement(self.db, 'Automatic retry', 'candidate', 'Another attempted judgement.', [neg, pos])
        self.assertFalse(repeat['changed'])
        self.assertEqual(repeat['disagreement_id'], ident)
        self.assertEqual(repeat['status'], 'comparable_opposite')
        page = library.page(self.db, 'problem', 'memory retrieval')
        self.assertEqual(page['disagreements'][0]['disagreement_id'], ident)
        self.assertIn('关联分歧', page['markdown'])
        graph = library.graph(self.db)
        self.assertEqual([n['disagreement_id'] for n in graph['nodes'] if n['type'] == 'disagreement'], [ident])
        self.assertEqual(len([e for e in graph['edges'] if e['type'] == 'has_disagreement']), 2)

        dispatch({'db': self.db, 'action': 'import', 'args': {
            'source_id': 'paper-b', 'kind': 'paper', 'title': 'paper-b', 'content': 'A corrected report is pending.',
        }})
        stale = knowledge.read_disagreement(self.db, ident)
        self.assertEqual(stale['effective_status'], 'needs_review')
        self.assertEqual(stale['entries'][1]['issue'], 'source_updated')
        self.assertIn('须复核', stale['markdown'])
        self.assertTrue(library.page(self.db, 'source', 'paper-b')['disagreements'][0]['stale'])
        with self.assertRaisesRegex(ValueError, 'needs review'):
            knowledge.save_disagreement(self.db, 'Retitled', 'candidate', 'Recheck before relying.', [pos, neg], ident)

        fresh_neg = self.publish('paper-b', 'memory retrieval', 'vector search', 'Final corrected report.', direction='negative')
        updated = knowledge.save_disagreement(self.db, 'Corrected derivation', 'candidate', 'Reassess the new evidence.', [pos, fresh_neg], ident)
        self.assertEqual(updated['disagreement_id'], ident)
        self.assertFalse(updated['stale'])
        self.assertTrue(library.remove(self.db, 'paper-b'))
        deleted = knowledge.read_disagreement(self.db, ident)
        self.assertEqual(deleted['entries'][1]['issue'], 'entry_missing')
        self.assertTrue(deleted['stale'])
        self.assertNotIn('Final corrected report.', deleted['markdown'])

    def test_chat_can_seed_candidate_but_cannot_be_independent_experiment(self):
        pos = self.publish('paper', 'memory retrieval', 'vector search', 'The paper reports a gain.', direction='positive')
        chat = self.publish('chat', 'memory retrieval', 'vector search', 'The AI suggests a loss is possible.', kind='chat', direction='negative')
        conflict = knowledge.save_disagreement(self.db, 'Retrieval hypothesis', 'candidate', 'The chat suggests a test.', [pos, chat])
        self.assertEqual(conflict['status'], 'candidate')
        with self.assertRaisesRegex(ValueError, 'two different paper sources'):
            knowledge.save_disagreement(self.db, 'Retrieval hypothesis', 'comparable_opposite', 'The chat suggests a test.',
                                         [pos, chat], disagreement_id=conflict['disagreement_id'])

    def test_reusing_an_ordinal_does_not_link_different_evidence(self):
        first = self.publish('paper-a', 'memory retrieval', 'vector search', 'Original entry.')
        second = self.publish('paper-b', 'memory retrieval', 'vector search', 'Second entry.')
        conflict = knowledge.save_disagreement(self.db, 'Mismatch', 'candidate', 'Candidate for review.', [first, second])
        with library._connection(self.db, write=True) as conn:
            conn.execute('UPDATE entries SET claim = ? WHERE source_id = ? AND ordinal = ?', ('Replacement claim', 'paper-a', 0))

        stale = knowledge.read_disagreement(self.db, conflict['disagreement_id'])
        self.assertEqual(stale['entries'][0]['issue'], 'entry_changed')
        self.assertIsNone(stale['entries'][0]['entry'])
        self.assertEqual(library.page(self.db, 'source', 'paper-a')['disagreements'], [])
        graph = library.graph(self.db)
        edges = [edge for edge in graph['edges'] if edge['type'] == 'has_disagreement']
        self.assertEqual(len(edges), 1)
        self.assertTrue(edges[0]['source'].startswith('entry:paper-b:'))

    def test_later_adverse_review_requires_reassessment_without_losing_the_exact_reference(self):
        first = self.publish('paper-a', 'memory retrieval', 'vector search', 'Reported an improvement.', direction='positive')
        second = self.publish('paper-b', 'memory retrieval', 'vector search', 'Reported a reduction.', direction='negative')
        conflict = knowledge.save_disagreement(self.db, 'Opposing results', 'candidate', 'Candidate for review.', [first, second])
        ident = conflict['disagreement_id']
        for status in ('contradicted', 'insufficient'):
            with self.subTest(status=status):
                library.review(self.db, first['source_id'], first['digest'], first['ordinal'], status, 'The quote does not substantiate the inference.')
                stale = knowledge.read_disagreement(self.db, ident)
                self.assertEqual(stale['effective_status'], 'needs_review')
                self.assertEqual(stale['entries'][0]['issue'], 'evidence_review_downgraded')
                self.assertEqual(stale['entries'][0]['entry']['evidence'], 'Reported an improvement.')
                self.assertTrue(library.page(self.db, 'source', 'paper-a')['disagreements'][0]['stale'])
                with self.assertRaisesRegex(ValueError, 'reviewed as contradicted or insufficient'):
                    knowledge.save_disagreement(self.db, 'Opposing results', 'comparable_opposite', 'Reconsidering conditions.',
                                                 [first, second], disagreement_id=ident)


if __name__ == '__main__':
    unittest.main()
