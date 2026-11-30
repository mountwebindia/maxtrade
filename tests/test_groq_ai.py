import json
import unittest
from unittest.mock import patch

import requests

from maxtrade.groq_ai import GROQ_URL, add_groq_review, groq_config, review_groq


class GroqReviewTests(unittest.TestCase):
    def setUp(self):
        self.key = 'test-key-not-real'
        self.config = groq_config({'GROQ_API_KEY': self.key}, environment={})

    def test_no_key_is_disabled_and_value_not_in_repr(self):
        self.assertIsNone(groq_config({}, environment={}))
        self.assertNotIn(self.key, repr(self.config))
        with self.assertRaises(ValueError):
            groq_config({'GROQ_API_KEY': self.key, 'GROQ_MODEL': 'unknown'}, environment={})

    @patch('maxtrade.groq_ai.requests.Session')
    def test_sends_public_evidence_only(self, session):
        post = session.return_value.__enter__.return_value.post
        post.return_value.status_code = 200
        post.return_value.content = json.dumps({'choices': [{'finish_reason': 'stop', 'message': {
            'content': json.dumps({'verdict': 'CLEAR', 'summary': 'Fixture', 'concerns': []})}}],
            'usage': {'prompt_tokens': 100}}).encode()
        result = review_groq(self.config, {
            'product': 'Spot', 'symbol': 'BTC', 'evidence': [],
            'paper_account': {'balance': 'private'}, 'agents': [{'account': 'private'}],
            'errors': [{'debug': 'private'}],
        })
        self.assertEqual(post.call_args.args, (GROQ_URL,))
        args = post.call_args.kwargs
        self.assertFalse(args['allow_redirects'])
        self.assertTrue(args['json']['response_format']['json_schema']['strict'])
        self.assertEqual(json.loads(args['json']['messages'][1]['content']),
                         {'product': 'Spot', 'symbol': 'BTC', 'evidence': []})
        self.assertTrue(result['shadow_only'])
        self.assertFalse(result['execution_enabled'])

    @patch('maxtrade.groq_ai.requests.Session')
    def test_invalid_and_unavailable_responses_do_not_approve(self, session):
        post = session.return_value.__enter__.return_value.post
        secrets = {'GROQ_API_KEY': self.key}
        report = {'symbol': 'BTC', 'decision': 'NO TRADE'}
        post.return_value.status_code = 200
        post.return_value.content = b'{"choices":[{"finish_reason":"length","message":{}}]}'
        add_groq_review(report, secrets)
        self.assertEqual(report['groq_review']['status'], 'UNAVAILABLE')
        post.side_effect = requests.ConnectionError(self.key)
        add_groq_review(report, secrets)
        self.assertEqual(report['decision'], 'NO TRADE')
        self.assertNotIn(self.key, repr(report))


    @patch('maxtrade.groq_ai.review_groq')
    def test_manager_snapshot_tracks_groq_result_without_changing_decision(self, review):
        from maxtrade.research import manager_reports

        report = {'agent': 'research-manager-v1', 'created_at': '2026-11-30T12:00:00+00:00',
                  'decision': 'NO TRADE', 'execution_enabled': False,
                  'ai_error': 'Azure was not configured',
                  'historical_shadow': {'status': 'UNAVAILABLE', 'reason': 'No dataset'}}
        report['agents'] = manager_reports(report)
        review.return_value = {'provider': 'Groq', 'status': 'AVAILABLE', 'verdict': 'CLEAR'}
        add_groq_review(report, session_config=self.config)
        roles = {role['agent']: role for role in report['agents']}
        self.assertEqual(roles['ai-reviewer']['status'], 'AVAILABLE')
        self.assertEqual(roles['ai-reviewer']['evidence_key'], 'groq_review')
        self.assertFalse(roles['ai-reviewer']['execution_enabled'])
        self.assertEqual(roles['historical-evidence']['blockers'], ['No dataset'])
        self.assertEqual(report['decision'], 'NO TRADE')
        self.assertFalse(report['execution_enabled'])

        with patch('maxtrade.groq_ai.groq_config', return_value=None):
            add_groq_review(report)
        roles = {role['agent']: role for role in report['agents']}
        self.assertEqual(roles['ai-reviewer']['status'], 'UNAVAILABLE')
        self.assertIn('session key', roles['ai-reviewer']['blockers'][0])
