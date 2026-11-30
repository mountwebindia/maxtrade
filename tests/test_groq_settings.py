import os
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from maxtrade.groq_ai import DEFAULT_MODEL
from maxtrade.groq_settings import KEY_INPUT, SESSION_CONFIG


class GroqSettingsTests(unittest.TestCase):
    @patch('maxtrade.groq_settings.review_groq')
    def test_masked_session_key_can_be_tested_and_cleared(self, review):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('GROQ_API_KEY', None)
            app = AppTest.from_string(
                'from maxtrade.groq_settings import render_groq_settings\n'
                'render_groq_settings({})'
            ).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.text_input(key=KEY_INPUT).proto.type,
                             app.text_input(key=KEY_INPUT).proto.PASSWORD)
            self.assertTrue(app.button(key='groq_test').proto.disabled)
            self.assertEqual(DEFAULT_MODEL, 'openai/gpt-oss-120b')

            app.text_input(key=KEY_INPUT).set_value('test-private-key')
            next(b for b in app.button if b.label == 'Use key for this session').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.text_input(key=KEY_INPUT).value, '')
            self.assertEqual(app.session_state[SESSION_CONFIG].model, DEFAULT_MODEL)
            self.assertFalse(app.button(key='groq_test').proto.disabled)
            app.button(key='groq_test').click().run()
            self.assertTrue(any('connection verified' in x.value for x in app.success))
            self.assertEqual(review.call_args.args[0].model, DEFAULT_MODEL)

            next(b for b in app.button if b.label == 'Clear session key').click().run()
            self.assertFalse(app.exception)
            self.assertNotIn(SESSION_CONFIG, app.session_state)
            self.assertTrue(app.button(key='groq_test').proto.disabled)
