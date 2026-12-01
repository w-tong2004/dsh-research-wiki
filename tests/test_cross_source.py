"""End-to-end synthetic tests. No existing database, paper identifiers or model files are needed."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from store import ccfa_builtin, embedding, experience, library, search_v1, workspace


class ControlledEncoder:
    """Make other papers' cards closer than the target card, but nominate the target title."""
    model_id = 'synthetic-cross-source/1'
    dimension = 2

    def encode_queries(self, texts):
        return [[1, 0] for _ in texts]

    def encode_passages(self, texts):
        result = []
        for text in texts:
            if text.startswith('Calibration by alternating wells'):
                result.append([1, 0])
            elif 'neighbour' in text:
                result.append([0.9, 0.1])
            else:
                result.append([0.1, 0.9])
        return result


class ControlledReranker:
    model_id = 'synthetic-verifier/1'

    def __init__(self, needle):
        self.needle = needle
        self.seen = set()

    def score(self, query, texts):
        self.seen.update(texts)
        return [float(self.needle in text) for text in texts]


class CrossSourceTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = str(Path(root.name) / 'synthetic.sqlite3')
        self.encoder = ControlledEncoder()

    def add(self, sid, title, text, findings=(), kind='paper'):
        rev = sha256(text.encode()).hexdigest()
        library.put(self.db, sid, kind, title, text, rev)
        if findings:
            chunk = library.read_source(self.db, sid, limit=10000)
            library.checkpoint(self.db, sid, rev, 0, len(text), chunk['receipt'], 'Fixture.', list(findings))
            library.finalize(self.db, sid, rev)
        return rev

    def build(self):
        for _ in range(50):
            if search_v1.build_index(self.db, encoder=self.encoder, batch_size=128)['complete']:
                return
        self.fail('Fixture index did not converge')

    def test_title_nominates_deep_finding_with_verified_quote(self):
        for i in range(3):
            quotes = [f'The neighbour recorded replicate {i}-{j}.' for j in range(20)]
            findings = [dict(problem='Water sampling', method='Log a batch', claim=q, evidence=q) for q in quotes]
            self.add(f'other-{i}', 'Batch variation in wells', '\n'.join(quotes), findings)
        line = 'Blinded controls identified the carryover.'
        body = 'Reading A.\n' + line + '\nReading B.'
        ref = self.add('best', 'Calibration by alternating wells', body, [
            dict(problem='Water sampling', method='Rotate blinded controls', claim='Corrected drift', evidence=line)
        ])
        self.build()
        ranker = ControlledReranker('Rotate blinded controls')
        out = search_v1.search(self.db, '怎样识别传感测量误差？', limit=5, scope='paper', encoder=self.encoder, rerank=ranker)
        self.assertTrue(out['semantic_available'])
        self.assertEqual(out['reranker'], ranker.model_id)
        top = out['hits'][0]
        self.assertEqual((top['source_id'], top['target_kind'], top['digest']), ('best', 'entry', ref))
        self.assertEqual((top['evidence_start'], top['evidence_end'], top['evidence_quote']),
                         (body.index(line), body.index(line)+len(line), line))
        page = library.read_source(self.db, 'best', digest=ref, offset=top['evidence_start'], limit=len(line))
        self.assertEqual(page['content'], line)

    def test_live_skill_raw_passages_exemplar_archive_and_no_model(self):
        data = json.dumps({'instance_id':'recovery-quota','resolved': True})
        good = self.add('success','Workflow',data,kind='trajectory')
        card = experience.dispatch(self.db,'experience_distill',{'source_id':'success','digest':good})
        raw = 'A new pressure sensor estimated the water table.'
        self.add('unreviewed','Field notebook',raw,kind='note')
        text = 'Report the caveat before the number.'
        rev = self.add('legacy-writing','Old writing sample',text,kind='exemplar')
        ccfa_builtin.dispatch(self.db,'ccfa_exemplar',{'source_id':'legacy-writing','digest':rev,
            'story_pattern':'Editorial move unique to this card','venue':'Synthetic venue'})
        self.build()
        for query,needle,kind,phrase in (
            ('recovery-quota','recovery-quota','experience',data),
            ('pressure sensor','pressure sensor','passage',raw),
            ('caveat','caveat','passage',text),
        ):
            result = search_v1.search(self.db,query,limit=5,encoder=self.encoder,rerank=ControlledReranker(needle))
            hits = [h for h in result['hits'] if h['target_kind']==kind and h['evidence_quote']==phrase]
            self.assertTrue(hits)
            if kind=='experience':
                self.assertEqual(hits[0]['uri'],card['uri'])
        archived = workspace.dispatch(self.db,'archive_list',{'kind':'exemplars','query':'Editorial move'})
        self.assertEqual(archived['items'][0]['evidence']['quote'],text)
        with patch.object(embedding,'get_encoder',side_effect=embedding.EmbeddingUnavailable('offline')):
            fallback = search_v1.search(self.db,'pressure sensor',limit=5)
        self.assertEqual(fallback['channels'],['keyword'])
        self.assertFalse(fallback['semantic_available'])
        self.assertTrue(any(h['evidence_quote']==raw for h in fallback['hits']))

    def test_verbatim_passage_without_findings_survives_structured_neighbors(self):
        for k in range(8):
            lines = [f'The neighbour recorded intervention {k}-{i}.' for i in range(8)]
            findings = [dict(problem='Water sampling',method='Report counts',claim=q,evidence=q) for q in lines]
            self.add(f'paper-{k}','Water studies','\n'.join(lines),findings)
        phrase = 'copper-tempering'
        text = 'The unpublished rule is ' + phrase + '.'
        rev = self.add('raw-only','Field log',text,kind='note')
        self.build()
        ranker = ControlledReranker(phrase)
        out = search_v1.search(self.db,phrase,limit=5,encoder=self.encoder,rerank=ranker)
        self.assertTrue(any(phrase in pair for pair in ranker.seen))
        self.assertTrue(any(r['evidence_quote']==text and r['digest']==rev for r in out['hits']))


if __name__ == '__main__':
    unittest.main()
