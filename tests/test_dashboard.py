import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from maxtrade.presentation import signal_card
from maxtrade.settings import azure_openai_config, credential_status


class DashboardTests(unittest.TestCase):
    def test_chart_signal_persistence_skips_repeat_stale_and_spot(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace
        from maxtrade.chart_page import persist_chart_signals
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        snapshot = {'selection': ('Futures', '1h', 'B-BTC_USDT'), 'fetched': now.isoformat(),
                    'candles': [{'time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}],
                    'analyses': [SimpleNamespace(action='SHORT', entry=100, stop=110, target=80, reason='Downtrend')]}
        with patch('maxtrade.history.ScanHistory') as history, \
                patch('maxtrade.notifications.deliver_dashboard_notifications') as deliver:
            persist_chart_signals(snapshot)
            persist_chart_signals(dict(snapshot), snapshot)
            persist_chart_signals(dict(snapshot, fetched=(now + timedelta(hours=1)).isoformat()))
            persist_chart_signals(dict(snapshot, selection=('Spot', '1h', 'B-BTC_USDT')))
        history.return_value.save.assert_called_once()
        self.assertEqual(history.return_value.save.call_args.args[4][0]['Signal'], 'SHORT')
        self.assertEqual(deliver.call_count, 2)

    def test_futures_scan_saves_then_delivers_notifications(self):
        import tempfile
        from maxtrade.history import ScanHistory
        with tempfile.TemporaryDirectory() as directory, \
                patch('maxtrade.history.ScanHistory', side_effect=lambda path=None: ScanHistory(Path(directory) / 'history.sqlite3')), \
                patch('maxtrade.scanner.scan_futures', return_value=[]), \
                patch('maxtrade.coindcx.CoinDCXClient'), \
                patch('maxtrade.notifications.deliver_dashboard_notifications') as deliver:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py'), default_timeout=20).run()
            app.radio[0].set_value('Futures').run()
            next(button for button in app.button if button.label == 'Scan markets now').click().run()
            self.assertFalse(app.exception)
            deliver.assert_called_once()
            self.assertEqual(deliver.call_args.args[0].recent()[0]['product'], 'Futures')

    def test_notification_history_failure_does_not_abort_rendering(self):
        def render():
            import sqlite3
            import streamlit as st
            from unittest.mock import patch
            from maxtrade.notifications import render_telegram_settings
            with patch('maxtrade.history.ScanHistory',
                       side_effect=sqlite3.DatabaseError('database disk image is malformed')):
                render_telegram_settings()
            st.markdown('Rendering continued')

        app = AppTest.from_function(render, default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertTrue(any('Notification history unavailable' in item.value for item in app.warning))
        self.assertTrue(any('Rendering continued' in item.value for item in app.markdown))

    def test_gemini_private_settings_are_atomic_and_owner_only(self):
        import tempfile
        from maxtrade.settings import load_gemini_settings, save_gemini_settings
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private/gemini.json'
            self.assertEqual(load_gemini_settings(path), {})
            save_gemini_settings('gemini-2.5-flash', 'test-private-key', path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            original = path.read_bytes()
            self.assertEqual(load_gemini_settings(path)['GEMINI_MODEL'], 'gemini-2.5-flash')
            with self.assertRaises(ValueError):
                save_gemini_settings('invalid-model', 'replacement-key', path)
            self.assertEqual(path.read_bytes(), original)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                load_gemini_settings(path)

    def test_gemini_credentials_save_clears_key_and_preserves_ai_mode(self):
        def render():
            import streamlit as st
            from unittest.mock import patch
            from maxtrade.azure_ai import render_azure_settings
            with patch('maxtrade.paper.PaperLedger') as ledger, \
                    patch('maxtrade.settings.azure_openai_config', return_value=None), \
                    patch('maxtrade.settings.claude_config', return_value=None), \
                    patch('maxtrade.settings.load_gemini_settings', return_value={}), \
                    patch('maxtrade.settings.save_gemini_settings') as save:
                ledger.return_value.ai_mode.return_value = 'Azure-assisted'
                ledger.return_value.gemini_shadow_enabled.return_value = False
                render_azure_settings()
                if save.called:
                    st.session_state['credentials_saved'] = save.call_args.args[0]
                st.session_state['ai_mode_changes'] = ledger.return_value.set_ai_mode.call_count
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        app.text_input(key='gemini_api_key').set_value('test-private-key')
        next(button for button in app.button if button.label == 'Save Gemini credentials').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_input(key='gemini_api_key').value, '')
        self.assertEqual(app.session_state['ai_mode_changes'], 0)
        self.assertFalse(any('test-private-key' in item.value for item in app.markdown))

    def test_gemini_shadow_toggle_preserves_existing_ai_options(self):
        def render():
            from unittest.mock import patch
            import streamlit as st
            from maxtrade.azure_ai import render_azure_settings
            with patch('maxtrade.paper.PaperLedger') as ledger, \
                    patch('maxtrade.settings.azure_openai_config', return_value=None), \
                    patch('maxtrade.settings.claude_config', return_value=None), \
                    patch('maxtrade.settings.gemini_shadow_config', return_value=object()):
                ledger.return_value.ai_mode.return_value = 'Azure-assisted'
                ledger.return_value.gemini_shadow_enabled.return_value = False
                render_azure_settings()
                st.session_state['shadow_saves'] = [call.args[0] for call in
                    ledger.return_value.set_gemini_shadow.call_args_list]
                st.session_state['mode_saves'] = ledger.return_value.set_ai_mode.call_count
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.radio(key='ai_mode').options, ['Deterministic', 'Azure-assisted'])
        self.assertEqual(app.radio(key='ai_mode').value, 'Azure-assisted')
        app.toggle(key='gemini_shadow_enabled').set_value(True).run()
        app.button(key='gemini_shadow_save').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state['shadow_saves'], [True])
        self.assertEqual(app.session_state['mode_saves'], 0)

    def test_directional_cards_and_options_comments_are_visible(self):
        for action, style in [('LONG', 'long'), ('SHORT', 'short'), ('WATCH CALL', 'long'), ('WATCH PUT', 'short')]:
            row = {'Market': 'BTC', 'Signal': action, 'Reason': 'Verified reason'}
            if action.startswith('WATCH'):
                row['Source'] = 'Deribit'
            card = signal_card(row)
            self.assertIn(f'signal-{style}', card)
            self.assertIn('Verified reason', card)
            if action.startswith('WATCH'):
                self.assertIn('buy approval nahi', card)

    def test_shared_chart_route_keeps_alternative_coins(self):
        def render():
            from maxtrade.chart_page import render_chart_controls
            render_chart_controls(workspace=True)
        app = AppTest.from_function(render)
        app.query_params.update({'view': 'chart', 'product': 'Spot', 'pair': 'B-BTC_USDT'})
        app.run()
        self.assertFalse(app.exception)
        self.assertIn('ETHUSDT', app.selectbox(key='chart_market_Spot').options)

    def test_signal_evidence_is_read_only_escaped_and_directional(self):
        from maxtrade.presentation import signal_evidence
        row = {'Signal': 'LONG', 'Entry': 100, 'Stop': 95, 'Target': 110,
               'Signal candle time': 0, 'Reason': '<script>blocked</script>',
               'Quality': {'blockers': ['<unsafe>']}}
        evidence = signal_evidence(row)
        self.assertIn('BUY setup', evidence)
        self.assertIn('Research only', evidence)
        self.assertIn('Reward / risk 2.00', evidence)
        self.assertIn('01 Jan 1970 00:00 UTC', evidence)
        self.assertIn('&lt;script&gt;', evidence)
        self.assertNotIn('<script>', evidence)
        self.assertIn('&lt;unsafe&gt;', evidence)
        self.assertIn('Does not change the baseline signal', evidence)
        for changes in ({'Stop': 100}, {'Target': float('nan')}, {'Signal': 'NO TRADE'},
                        {'Signal': 'SHORT'}, {'Entry': None}):
            self.assertNotIn('Reward / risk', signal_evidence({**row, **changes}))
        self.assertIn('SELL setup', signal_evidence({**row, 'Signal': 'SHORT', 'Stop': 105, 'Target': 90}))
        self.assertIn('WAIT', signal_evidence({'Signal': 'NO TRADE'}))
        self.assertIn('Closed-candle time unavailable', signal_evidence({'Signal candle time': 'invalid'}))

    def test_market_list_search_and_session_stars(self):
        def render():
            from maxtrade.presentation import render_market_list
            render_market_list([{'Market': 'BTCUSDT', 'Price': 100, 'Signal': 'LONG'},
                                {'Market': 'ETHUSDT', 'Price': 50, 'Signal': 'NO TRADE'}], 'watch')
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)

        app.button(key='watch_favorite_BTCUSDT').click().run()
        self.assertEqual(app.session_state['market_favorites'], ['BTCUSDT'])
        app.toggle(key='watch_starred').set_value(True).run()
        self.assertEqual([item.label for item in app.expander], ['BTCUSDT details'])
        app.text_input(key='watch_search').set_value('eth').run()
        self.assertEqual(len(app.expander), 0)
        app.toggle(key='watch_starred').set_value(False).run()
        self.assertEqual([item.label for item in app.expander], ['ETHUSDT details'])
        self.assertFalse(app.exception)

    def test_snapshot_age_and_market_priority_are_explicit(self):
        from datetime import datetime, timezone
        from maxtrade.presentation import snapshot_status
        now = datetime(2026, 10, 14, 12, tzinfo=timezone.utc)
        self.assertIn('5 min old', snapshot_status('2026-10-14T11:55:00Z', now))
        self.assertIn('Archived snapshot', snapshot_status('2026-10-14T11:55:00Z', now, archived=True))
        self.assertIn('Not live', snapshot_status('2026-10-14T11:55:00Z', now))
        for timestamp in ('invalid', '2026-10-14T13:00:00Z', '2026-10-14T11:55:00'):
            self.assertIn('Freshness unverified', snapshot_status(timestamp, now))
        def render():
            from maxtrade.presentation import render_market_list
            render_market_list([{'Market': 'WAIT', 'Signal': 'NO TRADE'},
                                {'Market': 'BUY', 'Signal': 'LONG'},
                                {'Market': 'ERROR', 'Signal': 'DATA ERROR'}], 'priority')
        app = AppTest.from_function(render).run()
        app.selectbox(key='priority_order').set_value('Setups first').run()
        self.assertEqual(app.expander[0].label, 'BUY details')
        app.selectbox(key='priority_order').set_value('Data errors first').run()
        self.assertEqual(app.expander[0].label, 'ERROR details')
        self.assertFalse(app.exception)

    def test_paper_position_views_are_read_only_and_filter_states(self):
        def render():
            from unittest.mock import patch
            from maxtrade.research import render_paper_positions
            rows = [dict(id=index, symbol='B-BTC_USDT', state=state, entry=100, stop=95, target=110,
                         quantity=1, pnl=-5, exit=95) for index, state in enumerate(['OPEN', 'PENDING', 'CLOSED', 'CANCELLED'])]
            with patch('maxtrade.paper.PaperLedger') as ledger:
                ledger.return_value.positions.return_value = rows
                render_paper_positions()
                self_mutations = [call for call in ledger.return_value.method_calls if call[0] != 'positions']
                assert not self_mutations
        app = AppTest.from_function(render).run()
        self.assertEqual(len(app.expander), 2)
        self.assertTrue(any('not a filled position' in item.value for item in app.caption))
        app.radio(key='positions_status').set_value('Closed').run()
        self.assertEqual(len(app.expander), 1)
        self.assertEqual(app.metric[-1].value, '-5.00')
        app.radio(key='positions_status').set_value('Cancelled').run()
        self.assertIn('CANCELLED', app.expander[0].label)
        self.assertFalse(app.exception)

    def test_settings_prioritize_paper_account_and_group_connections(self):
        import streamlit as st

        with patch('maxtrade.auth.require_login'), \
                patch('maxtrade.research.render_paper_account', side_effect=lambda: st.markdown('#### Paper account')), \
                patch('maxtrade.azure_ai.render_azure_settings', side_effect=lambda: st.button('Test Azure connection', key='azure_test')), \
                patch('maxtrade.notifications.render_telegram_settings', side_effect=lambda: st.button('Test Telegram delivery', key='telegram_test')), \
                patch('maxtrade.history.ScanHistory'):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
            self.assertFalse(app.exception)
            labels = [item.label for item in app.expander]
            for label in ('AI research', 'Telegram alerts', 'Exchange configuration'):
                self.assertIn(label, labels)
            headings = [item.value for item in app.markdown]
            self.assertLess(headings.index('#### Paper account'), headings.index('#### Connections'))
            self.assertEqual(app.button(key='azure_test').label, 'Test Azure connection')
            self.assertEqual(app.button(key='telegram_test').label, 'Test Telegram delivery')
            styles = headings[0]
            self.assertIn('.st-key-navigation [role="tablist"] { position: fixed;', styles)
            self.assertNotIn('\n            [role="tablist"] { position: fixed;', styles)
            self.assertIn('.st-key-login_form { max-width: 440px;', styles)
            self.assertNotIn('[data-testid="stForm"] { max-width: 440px;', styles)
            self.assertNotIn('.st-key-chart_product { position: fixed;', styles)
            self.assertTrue(any('class="desk-title">MaxTrade</div>' in item.value
                                for item in app.markdown))

    def test_chart_display_controls_are_grouped_and_preserve_preferences(self):
        def render():
            from maxtrade.chart_page import render_chart_controls
            render_chart_controls()

        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.get('popover')), 2)
        self.assertEqual(app.selectbox(key='chart_theme').value, 'Light')
        app.selectbox(key='chart_theme').select('Dark').run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox(key='chart_theme').value, 'Dark')
        self.assertTrue(app.toggle(key='chart_signals').value)
        self.assertTrue(app.toggle(key='chart_wheel_zoom').value)
        app.toggle(key='chart_wheel_zoom').set_value(False).run()
        self.assertFalse(app.toggle(key='chart_wheel_zoom').value)

    def test_chart_only_controls_preserve_selection_and_hide_dashboard_research(self):
        def render():
            from unittest.mock import patch
            from maxtrade.chart_page import render_chart_page
            with patch('maxtrade.chart_page.render_chart_snapshot'), patch('maxtrade.chart_page.render_market_research') as research:
                render_chart_page(workspace=True)
                research.assert_not_called()
        app = AppTest.from_function(render)
        import json
        layout = {'chart_wheel_zoom': True, 'chart_window': 'Custom UTC range',
              'chart_from': '2026-10-07T00:00:00+00:00', 'chart_to': '2026-10-08T00:00:00+00:00'}
        app.query_params.update({'view': 'chart', 'product': 'Options', 'pair': 'ETH', 'interval': '15m',
                    'layout': json.dumps(layout)})
        app.run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.radio(key='chart_interval').value, '15m')
        self.assertEqual(app.selectbox(key='chart_underlying').value, 'ETH')
        self.assertTrue(app.toggle(key='chart_wheel_zoom').value)
        self.assertEqual(app.selectbox(key='chart_window').value, 'Custom UTC range')
        self.assertEqual(json.loads(app.query_params['layout'])['chart_from'], layout['chart_from'])
        self.assertNotIn('Chart settings', [item.label for item in app.expander])
        app.radio(key='chart_interval').set_value('5m').run()
        self.assertFalse(app.exception)
        self.assertEqual(app.query_params['interval'], '5m')
        app.radio(key='chart_interval').set_value('Custom').run()
        app.selectbox(key='chart_custom_minutes').select(120).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.query_params['interval'], '120m')
        self.assertEqual(app.selectbox(key='chart_underlying').value, 'ETH')
        app.button(key='chart_back').click().run()
        self.assertFalse(app.exception)
        self.assertNotIn('view', app.query_params)
        self.assertEqual(app.session_state['navigation'], 'Chart')
        self.assertEqual(app.selectbox(key='chart_underlying').value, 'ETH')

    def test_options_minute_workspace_uses_underlying_feed_without_research(self):
        def render():
            import time
            from unittest.mock import patch
            import streamlit as st
            from maxtrade.chart_page import render_chart_snapshot
            duration = 300000
            last = int(time.time() * 1000) // duration * duration
            bars = [{'time': last - (80 - index) * duration, 'open': 100, 'high': 102,
                     'low': 99, 'close': 101, 'volume': 10} for index in range(81)]
            st.session_state['chart_paper_fills'] = False
            with patch('maxtrade.chart_page.require_chart_login'), patch('maxtrade.chart_page.DeribitClient') as client:
                client.return_value.underlying_candles.return_value = bars
                cached = 'chart_snapshot' in st.session_state
                render_chart_snapshot('Options', '5m', 'BTC', False, workspace=True)
                if cached:
                    client.return_value.underlying_candles.assert_not_called()
                else:
                    client.return_value.underlying_candles.assert_called_once_with('BTC', '5m', include_open=True)
                client.return_value.futures_candles.assert_not_called()
                client.return_value.instruments.assert_not_called()
        app = AppTest.from_function(render).run(timeout=15)
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertTrue(any(item.value == 'Trade decision' for item in app.subheader))
        app.button(key='chart_zoom_in').click().run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state['chart_price_zoom'], 1.25)
        app.button(key='chart_zoom_out').click().run(timeout=15)
        self.assertEqual(app.session_state['chart_price_zoom'], 1.0)
        app.button(key='chart_pan_up').click().run(timeout=15)
        self.assertEqual(app.session_state['chart_price_offset'], .3)
        app.button(key='chart_pan_down').click().run(timeout=15)
        self.assertEqual(app.session_state['chart_price_offset'], 0.0)
        app.button(key='chart_pan_up').click().run(timeout=15)
        app.button(key='chart_zoom_in').click().run(timeout=15)
        app.button(key='chart_zoom_reset').click().run(timeout=15)
        self.assertEqual(app.session_state['chart_price_zoom'], 1.0)
        self.assertEqual(app.session_state['chart_price_offset'], 0.0)

    def test_chart_workspace_url_contains_only_selection_and_layout(self):
        import json
        from urllib.parse import parse_qs
        from maxtrade.chart_page import chart_workspace_url
        preferences = {'chart_style': 'Candles', 'chart_indicators': ['EMA 20']}
        query = parse_qs(chart_workspace_url('Spot', 'B-BTC_USDT', '5m', preferences)[1:])
        self.assertEqual(query['view'], ['chart'])
        self.assertEqual(query['interval'], ['5m'])
        self.assertEqual(json.loads(query['layout'][0]), preferences)
        self.assertEqual(set(query), {'view', 'product', 'pair', 'interval', 'layout'})

    def test_worker_diagnostics_distinguishes_heartbeat_health(self):
        def render(status):
            from datetime import datetime, timezone
            from maxtrade.research import render_worker_diagnostics
            render_worker_diagnostics(status, [], datetime(2026, 10, 7, 12, tzinfo=timezone.utc))

        cases = [(None, 'no completed cycle'),
                 ({'finished_at': '2026-10-07T11:00:00+00:00', 'mode': 'watch', 'failures': 0}, 'stale heartbeat'),
                 ({'finished_at': '2026-10-07T13:00:00+00:00', 'mode': 'watch', 'failures': 0}, 'future-dated'),
                 ({'finished_at': '2026-10-07T11:59:00+00:00', 'mode': 'watch', 'failures': 2}, 'with failures'),
                 ({'finished_at': '2026-10-07T11:59:00+00:00', 'mode': 'one-shot', 'failures': 0}, 'one-shot')]
        for status, expected in cases:
            with self.subTest(expected=expected):
                app = AppTest.from_function(render, args=(status,)).run()
                self.assertFalse(app.exception)
                self.assertTrue(any(expected in warning.value for warning in app.warning))

    def test_azure_diagnostics_distinguishes_failure_veto_and_clear(self):
        def render():
            from datetime import datetime, timezone
            from maxtrade.research import render_worker_diagnostics
            base = {'symbol': 'B-BTC_USDT', 'created_at': '2026-10-07T11:59:00+00:00',
                    'ai_mode': 'Azure-assisted'}
            reports = [dict(base, ai_error='Azure review timed out; paper entries blocked.'),
                       dict(base, ai_review={'verdict': 'VETO', 'summary': 'Conflicting evidence',
                                             'concerns': ['Material event risk']}),
                       dict(base, ai_review={'verdict': 'CLEAR', 'summary': 'No additional concern', 'concerns': []}),
                       dict(base, ai_review={'verdict': 'CLEAR', 'summary': 'Limited coverage',
                                             'concerns': ['Coverage incomplete']})]
            render_worker_diagnostics(None, reports, datetime.now(timezone.utc))

        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertTrue(any('timed out' in warning.value for warning in app.warning))
        self.assertTrue(any('VETO' in warning.value for warning in app.warning))
        self.assertTrue(any('CLEAR' in warning.value for warning in app.warning))
        self.assertTrue(any('Other evidence and risk gates still apply' in item.value for item in app.success))
        self.assertTrue(any('Material event risk' in item.value for item in app.text))

    def test_azure_transport_failures_are_distinct_and_redacted(self):
        import requests
        from maxtrade.azure_ai import review_evidence

        config = azure_openai_config({'AZURE_OPENAI_API_KEY': 'test-private-key'}, {})
        for failure, expected in [(requests.Timeout('test-private-key'), 'timed out'),
                                  (requests.ConnectionError('test-private-key'), 'network request failed')]:
            with self.subTest(expected=expected), patch('maxtrade.azure_ai.requests.Session') as session:
                session.return_value.__enter__.return_value.post.side_effect = failure
                with self.assertRaises(ValueError) as raised:
                    review_evidence(config, {'evidence': []})
                self.assertIn(expected, str(raised.exception))
                self.assertNotIn('test-private-key', str(raised.exception))

    def test_azure_backend_configuration_is_optional_validated_and_redacted(self):
        self.assertIsNone(azure_openai_config({}, {}))
        values = {"AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com/",
                  "AZURE_OPENAI_DEPLOYMENT": "research-model", "AZURE_OPENAI_API_VERSION": "2024-10-21",
                  "AZURE_OPENAI_API_KEY": "test-private-key"}
        config = azure_openai_config({}, values)
        self.assertIsNotNone(config)
        self.assertEqual(config.endpoint, "https://example.openai.azure.com")
        self.assertNotIn("test-private-key", repr(config))
        self.assertEqual(azure_openai_config({"AZURE_OPENAI_DEPLOYMENT": "override"}, values).deployment, "override")
        for name, invalid in [("AZURE_OPENAI_API_KEY", ""), ("AZURE_OPENAI_ENDPOINT", "http://example.com"),
                              ("AZURE_OPENAI_ENDPOINT", "https://user:password@example.com"),
                              ("AZURE_OPENAI_DEPLOYMENT", "bad/name"), ("AZURE_OPENAI_API_VERSION", "latest")]:
            with self.subTest(name=name, invalid=invalid), self.assertRaises(ValueError):
                azure_openai_config({}, dict(values, **{name: invalid}))

    def test_azure_responses_configuration_uses_deployment_defaults(self):
        config = azure_openai_config({'AZURE_OPENAI_API_KEY': 'test-private-key'}, {})
        self.assertEqual(config.endpoint, 'https://neilbisht.services.ai.azure.com/openai/v1/responses')
        self.assertEqual(config.deployment, 'gpt-6-astra-2')
        self.assertEqual(config.api_version, 'v1')
        self.assertNotIn('test-private-key', repr(config))
        for values in ({'AZURE_OPENAI_ENDPOINT': config.endpoint},
                       {'AZURE_OPENAI_API_KEY': 'test-private-key', 'AZURE_OPENAI_API_VERSION': '2024-10-21'},
                       {'AZURE_OPENAI_API_KEY': 'test-private-key', 'AZURE_OPENAI_ENDPOINT': config.endpoint + '?key=bad'},
                       {'AZURE_OPENAI_API_KEY': 'test-private-key', 'AZURE_OPENAI_ENDPOINT': 'https://example.com/other'}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                azure_openai_config(values, {})

    def setUp(self):
        login = patch("maxtrade.auth.require_login")
        login.start()
        self.addCleanup(login.stop)
        chart_login = patch("maxtrade.chart_page.require_chart_login")
        chart_login.start()
        self.addCleanup(chart_login.stop)

    def test_sidebar_navigation_tracks_tabs(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
        self.assertEqual([button.label for button in app.sidebar.button],
                         ["Signals", "Chart", "History", "Settings", "Sign out"])
        app.sidebar.button(key="menu_settings").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["navigation"], "Settings")
        app.sidebar.button(key="menu_signals").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["navigation"], "Signals")

    def test_ai_mode_and_paper_automation_controls_are_visible(self):
        with patch('maxtrade.paper.PaperLedger.ai_mode', return_value='Deterministic'), \
            patch('maxtrade.settings.azure_openai_config', return_value=None), \
            patch('maxtrade.settings.claude_config', return_value=None):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py'), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.radio(key='ai_mode').value, 'Deterministic')
        self.assertTrue(app.button(key='azure_test').disabled)
        self.assertTrue(app.button(key='claude_test').disabled)
        self.assertTrue(any(button.key == 'paper_automation' for button in app.button))
        self.assertTrue(any(metric.label == 'Net paper win rate' for metric in app.metric))

    def test_gold_scan_and_daily_accuracy_controls(self):
        with patch("maxtrade.scanner.scan_spot", return_value=[]) as scanner, \
                patch("maxtrade.coindcx.CoinDCXClient"):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            app.selectbox(key="scan_asset_group").select("Gold-backed tokens").run()
            next(button for button in app.button if button.label == "Scan markets now").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(scanner.call_args.kwargs["gold_only"])
            self.assertTrue(any("not gold options" in caption.value for caption in app.caption))
            app.radio(key='history_view').set_value('Records').run()
            self.assertTrue(any(button.key == "accuracy_update" for button in app.button))

    def test_daily_accuracy_filters_prediction_details_by_date(self):
        def render():
            from unittest.mock import Mock
            from maxtrade.accuracy import render_daily_accuracy
            records = [{"scan_id": index, "created_at": day + "T18:01:00+00:00", "product": "Spot",
                        "pair": "B-PAXG_USDT", "action": "LONG", "status": status,
                        "start_ms": 1791226800000, "stop": 90, "target": 120, "result_json": None}
                       for index, (day, status) in enumerate([("2026-10-05", "WIN"), ("2026-10-06", "LOSS")])]
            history = Mock()
            history.predictions.return_value = records
            render_daily_accuracy(history)

        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value["Target accuracy %"].tolist(), [0.0, 100.0])
        self.assertEqual(app.dataframe[1].value["Status"].tolist(), ["LOSS"])
        app.selectbox(key="accuracy_date_Spot").select("2026-10-05").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[1].value["Status"].tolist(), ["WIN"])
        self.assertEqual(app.dataframe[1].value["Stop"].tolist(), [90])
        self.assertEqual(app.dataframe[1].value["Target"].tolist(), [120])

    def test_market_research_run_saves_report_and_keeps_trade_gate_closed(self):
        from maxtrade.research import run_market_research
        from unittest.mock import Mock
        from datetime import datetime, timezone
        from time import time

        now = datetime.now(timezone.utc)
        end = int(time() * 1000) // 3600000 * 3600000
        candles = [{"time": end - (80 - index) * 3600000, "open": 100,
                    "high": 101, "low": 99, "close": 100} for index in range(80)]
        source = Mock()
        source.spot_candles.side_effect = [candles, ValueError("4h unavailable")]
        report = run_market_research(source, "Spot", "B-BTC_USDT", now)
        with patch("maxtrade.chart_page.CoinDCXClient") as chart_client, \
                patch("maxtrade.coindcx.CoinDCXClient"), \
                patch("maxtrade.research.run_market_research", return_value=report), \
                patch("maxtrade.research.fetch_sentiment", side_effect=ValueError("stale sentiment")), \
                patch("maxtrade.research.fetch_news", side_effect=ValueError("news unavailable")), \
                patch("maxtrade.research.fetch_derivatives", side_effect=ValueError("derivatives unavailable")), \
                patch("maxtrade.history.ScanHistory") as history:
            history.return_value.worker_status.return_value = None
            chart_client.return_value.spot_candles.return_value = candles
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.session_state["navigation"] = "Chart"
            app.run()
            next(button for button in app.button if button.key == "research_run").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["research_report"]["decision"], "NO TRADE")
            history.return_value.save_research.assert_called_once_with(report)
            self.assertTrue(any("4h unavailable" in item.value for item in app.warning))
            self.assertTrue(any("Coordinated decision: NO TRADE" in item.value for item in app.markdown))

    def test_live_chart_closed_signals_pause_and_hidden_tab(self):
        from time import time
        end = int(time() * 1000) // 3600000 * 3600000
        candles = [{"time": end - (80 - index) * 3600000, "open": 100,
                    "high": 101, "low": 99, "close": 100} for index in range(81)]
        with patch("maxtrade.chart_page.CoinDCXClient") as client, \
            patch('maxtrade.history.ScanHistory.recent_research', return_value=[]):
            client.return_value.spot_candles.return_value = candles
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.run()
            client.assert_not_called()
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.session_state["navigation"] = "Chart"
            app.run()
            self.assertFalse(app.exception)
            snapshot = app.session_state["chart_snapshot"]
            self.assertEqual(len(snapshot["display_candles"]), 81)
            self.assertEqual(len(snapshot["candles"]), 80)
            self.assertEqual(len(snapshot["analyses"]), 31)
            self.assertTrue(any(item.label == "Closed-candle details" for item in app.expander))
            self.assertTrue(any(item.value == "Trade decision" for item in app.subheader))
            self.assertTrue(any("Technical: WAIT / NO TRADE" in item.value for item in app.warning))
            self.assertTrue(any("No matching full research assessment" in item.value for item in app.markdown))
            self.assertTrue(any("Technical direction: NO TRADE" in item.value for item in app.markdown))
            details = next(item.value for item in app.dataframe if "EMA 20" in item.value.columns)
            self.assertEqual(details["RSI 14"].tolist(), [snapshot["analyses"][-1].rsi])
            self.assertEqual(details["Close"].tolist(), [snapshot["candles"][-1]["close"]])
            self.assertEqual(sum(item.label == "Market research" for item in app.expander), 1)
            self.assertEqual(app.selectbox(key="chart_style").options, ["Candles", "Line", "Area"])
            self.assertIn("MACD", app.multiselect(key="chart_indicators").options)
            self.assertIn("Support / resistance", app.multiselect(key="chart_indicators").options)
            self.assertIn("Daily pivots", app.multiselect(key="chart_indicators").value)
            self.assertTrue(any(button.key == "chart_csv" for button in app.get("download_button")))
            import json
            revision = json.loads(app.get("plotly_chart")[0].proto.spec)['layout']['yaxis']['uirevision']
            app.run()
            self.assertEqual(json.loads(app.get("plotly_chart")[0].proto.spec)['layout']['yaxis']['uirevision'], revision)
            app.selectbox(key="chart_style").select("Line").run()
            revision = json.loads(app.get("plotly_chart")[0].proto.spec)['layout']['yaxis']['uirevision']
            app.multiselect(key="chart_indicators").set_value([]).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.multiselect(key="chart_indicators").value, [])
            self.assertNotEqual(json.loads(app.get("plotly_chart")[0].proto.spec)['layout']['yaxis']['uirevision'], revision)
            self.assertTrue(any("Forming candle" in item.proto.body for item in app.get("html")))
            calls = client.return_value.spot_candles.call_count
            next(widget for widget in app.toggle if widget.key == "chart_live").set_value(False).run()
            app.run()
            self.assertEqual(client.return_value.spot_candles.call_count, calls)
            self.assertTrue(any("Paused" in item.proto.body for item in app.get("html")))
            next(button for button in app.button if button.key == "chart_refresh").click().run()
            self.assertEqual(client.return_value.spot_candles.call_count, calls + 1)
            AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            self.assertEqual(client.return_value.spot_candles.call_count, calls + 1)
            client.return_value.spot_candles.side_effect = ValueError('provider unavailable')
            next(button for button in app.button if button.key == "chart_refresh").click().run()
            app.run()
            self.assertTrue(app.session_state['chart_snapshot']['refresh_failed'])
            self.assertTrue(any('REFRESH FAILED' in item.value for item in app.caption))
            self.assertFalse(app.exception)

    def test_chart_trade_status_blocks_stale_and_wrong_market_assessments(self):
        def render():
            from types import SimpleNamespace
            from maxtrade.chart_page import render_trade_status
            import streamlit as st
            st.session_state['research_report'] = {'product': 'Spot', 'symbol': 'B-ETH_USDT'}
            latest = SimpleNamespace(action='LONG', reason='Trend aligned', entry=100, stop=95, target=110)
            render_trade_status('Spot', 'B-BTC_USDT', latest, True)

        with patch('maxtrade.paper.PaperLedger') as ledger, patch('maxtrade.history.ScanHistory') as history:
            ledger.return_value.account.return_value = {'kill_switch': True, 'occupied': False}
            ledger.return_value.automation_enabled.return_value = False
            history.return_value.worker_status.return_value = None
            app = AppTest.from_function(render).run()
            self.assertFalse(app.exception)
            self.assertTrue(any('WAIT / NO TRADE' in item.value for item in app.warning))
            self.assertTrue(any('No matching full research assessment' in item.value for item in app.markdown))
            self.assertTrue(any('Worker has not completed' in item.value for item in app.warning))
            self.assertTrue(any('chart direction alone cannot approve PAPER entry' in item.value for item in app.caption))
            self.assertFalse(app.metric)

    def test_chart_saved_worker_veto_is_not_overridden_by_risk_recheck(self):
        def render():
            from types import SimpleNamespace
            from maxtrade.chart_page import render_trade_status
            latest = SimpleNamespace(action='LONG', reason='Trend aligned', entry=100, stop=95, target=110)
            render_trade_status('Spot', 'B-BTC_USDT', latest, False)

        report = {'product': 'Spot', 'symbol': 'B-BTC_USDT', 'paper_policy': 'autonomous-paper-v1',
                  'created_at': '2026-10-07T10:00:00+00:00', 'expires_at': '2026-10-07T11:00:00+00:00',
                  'evidence': [], 'blockers': ['Worker private configuration unavailable; new entries blocked']}
        with patch('maxtrade.paper.PaperLedger') as ledger, patch('maxtrade.history.ScanHistory') as history, \
                patch('maxtrade.paper.coordinate', return_value={'decision': 'BUY', 'blockers': []}):
            ledger.return_value.account.return_value = {'kill_switch': False, 'occupied': False}
            ledger.return_value.automation_enabled.return_value = True
            ledger.return_value.ai_mode.return_value = 'Deterministic'
            history.return_value.recent_research.return_value = [{'report': report}]
            history.return_value.worker_status.return_value = None
            app = AppTest.from_function(render).run()
            self.assertFalse(app.exception)
            self.assertTrue(any('Technical: BUY SETUP' in item.value for item in app.info))
            self.assertTrue(any(item.value == 'Paper: WAIT / NO TRADE' for item in app.markdown))
            self.assertTrue(any('Worker private configuration unavailable' in item.value for item in app.text))
            self.assertEqual([metric.label for metric in app.metric], ['Research entry', 'Stop', 'Target'])
            self.assertEqual(app.dataframe[0].value['Timeframe'].tolist(), ['1h', '4h'])
            self.assertEqual(app.dataframe[0].value['Paper gate'].tolist(), ['BLOCKED', 'BLOCKED'])
            self.assertTrue(any('Setup invalidation:' in item.value for item in app.caption))
            self.assertTrue(any('private configuration to load successfully' in item.value for item in app.caption))

    def test_trade_blockers_show_actual_feed_and_ai_reasons(self):
        def render():
            from types import SimpleNamespace
            from maxtrade.chart_page import render_trade_status
            latest = SimpleNamespace(action='NO TRADE', reason='Trend not aligned')
            render_trade_status('Spot', 'B-BTC_USDT', latest, False)

        report = {'product': 'Spot', 'symbol': 'B-BTC_USDT', 'paper_policy': 'autonomous-paper-v1',
                  'created_at': '2026-10-10T10:00:00+00:00', 'expires_at': '2026-10-10T10:02:00+00:00',
                  'evidence': [], 'blockers': ['Technical evidence is not unanimously LONG'],
                  'derivatives_error': 'Feed request timed out',
                  'ai_review': {'verdict': 'UNCERTAIN', 'summary': 'Technical alignment absent',
                                'concerns': ['4h trend is not bullish']}}
        with patch('maxtrade.paper.PaperLedger') as ledger, patch('maxtrade.history.ScanHistory') as history, \
                patch('maxtrade.paper.coordinate', return_value={'decision': 'NO TRADE',
                      'blockers': ['Technical evidence is not unanimously LONG']}):
            ledger.return_value.account.return_value = {'kill_switch': False, 'occupied': False}
            ledger.return_value.automation_enabled.return_value = True
            ledger.return_value.ai_mode.return_value = 'Azure-assisted'
            ledger.return_value.positions.return_value = []
            history.return_value.recent_research.return_value = [{'report': report}]
            history.return_value.worker_status.return_value = None
            app = AppTest.from_function(render).run()
            self.assertFalse(app.exception)
            text = '\n'.join(item.value for item in app.text)
            self.assertIn('Derivatives unavailable: Feed request timed out', text)
            self.assertIn('AI verdict: UNCERTAIN', text)
            self.assertIn('AI concern: 4h trend is not bullish', text)
            self.assertNotIn('Risk review does not approve a BUY entry', text)
            self.assertTrue(any(item.value == 'Paper: WAIT / NO TRADE' for item in app.markdown))

            self.assertTrue(any('Both 1h and 4h must be LONG' in item.value for item in app.caption))
            self.assertTrue(any('does not submit orders or clear saved worker vetoes' in item.value for item in app.caption))

    def test_paper_blocker_requirements_preserve_policy_and_unknown_conditions(self):
        from maxtrade.presentation import paper_blocker_requirement
        self.assertIn('above -3%', paper_blocker_requirement('Paper kill switch, position cap or daily loss limit'))
        self.assertIn('non-shadow CLEAR', paper_blocker_requirement('Azure review veto, uncertainty or unavailable'))
        self.assertIn('current evidence', paper_blocker_requirement('Missing/stale derivatives evidence'))
        self.assertIn('does not approve entry', paper_blocker_requirement('Unrecognized saved veto'))

    def test_trade_decision_separates_saved_positions_and_does_not_mutate(self):
        def render():
            from types import SimpleNamespace
            from unittest.mock import patch
            from maxtrade.chart_page import render_trade_status
            latest = SimpleNamespace(action='SHORT', reason='Bearish trend', entry=200, stop=210, target=180)
            positions = [dict(id=7, symbol='B-BTC_USDT', state='OPEN', entry=100, stop=95, target=110),
                         dict(id=8, symbol='B-BTC_USDT', state='PENDING', entry=None, stop=90, target=120),
                         dict(id=9, symbol='B-ETH_USDT', state='OPEN', entry=50, stop=45, target=60),
                         dict(id=10, symbol='B-BTC_USDT', state='CLOSED', entry=80, stop=75, target=90)]
            with patch('maxtrade.paper.PaperLedger') as ledger, patch('maxtrade.history.ScanHistory') as history:
                ledger.return_value.account.return_value = {'kill_switch': True, 'occupied': True}
                ledger.return_value.automation_enabled.return_value = False
                ledger.return_value.positions.return_value = positions
                history.return_value.recent_research.return_value = []
                history.return_value.worker_status.return_value = None
                render_trade_status('Spot', 'B-BTC_USDT', latest, False)
                assert all(call[0] in {'account', 'automation_enabled', 'positions'}
                           for call in ledger.return_value.method_calls)
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertIn('SELL SETUP', app.info[0].value)
        self.assertEqual([metric.value for metric in app.metric],
                         ['200.00', '210.00', '180.00', '100.00', '95.00', '110.00', 'N/A', '90.00', '120.00'])
        text = '\n'.join(item.value for item in app.markdown)
        self.assertIn('PAPER #7 · OPEN · BUY filled', text)
        self.assertIn('PAPER #8 · PENDING · Queued · not filled', text)
        self.assertNotIn('PAPER #9', text)
        self.assertNotIn('PAPER #10', text)
        self.assertIn('PAPER kill switch ON', [item.value for item in app.text])

    def test_options_decision_does_not_use_underlying_as_premium_levels(self):
        def render():
            from types import SimpleNamespace
            from unittest.mock import patch
            from maxtrade.chart_page import render_trade_status
            with patch('maxtrade.paper.PaperLedger') as ledger, patch('maxtrade.history.ScanHistory') as history:
                ledger.return_value.account.return_value = {'kill_switch': True, 'occupied': False}
                ledger.return_value.automation_enabled.return_value = False
                ledger.return_value.positions.return_value = []
                history.return_value.recent_research.return_value = []
                history.return_value.worker_status.return_value = None
                render_trade_status('Options', 'BTC',
                                    SimpleNamespace(action='LONG', reason='Uptrend', entry=80000, stop=79000, target=82000), False)
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        self.assertEqual([metric.value for metric in app.metric], ['N/A', 'N/A', 'N/A'])
        self.assertTrue(any('Underlying bias is not contract approval' in item.value for item in app.caption))


    def test_backtest_results_invalidated_by_settings(self):
        from time import time
        end = int(time() * 1000) // 3600000 * 3600000
        candles = [{"time": end - (80 - index) * 3600000, "open": 100, "high": 101,
                    "low": 99, "close": 100} for index in range(80)]
        with patch("maxtrade.chart_page.CoinDCXClient") as client:
            client.return_value.spot_markets.return_value = [{"status": "active", "base_currency_short_name": "USDT",
                                                              "coindcx_name": "BTCUSDT", "pair": "B-BTC_USDT"}]
            client.return_value.spot_candles.return_value = candles
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.session_state["navigation"] = "Chart"
            app.run()
            next(button for button in app.button if button.key == "chart_browse").click().run()
            next(button for button in app.button if button.key == "chart_refresh").click().run()
            next(button for button in app.button if button.key == "replay_run").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any("No completed simulated trades" in item.value for item in app.info))
            next(widget for widget in app.number_input if widget.key == "replay_fee").set_value(20.0).run()
            self.assertFalse(app.exception)
            self.assertTrue(any("does not match" in item.value for item in app.caption))

    def test_chart_options_refresh_and_selection_invalidation(self):
        from datetime import datetime, timedelta, timezone
        from time import time
        now = datetime.now(timezone.utc)
        chain = [{'Expiry UTC': (now + timedelta(days=days)).isoformat(), 'Strike USD': 100} for days in (8, 21)]
        end = int(time() * 1000) // 3600000 * 3600000
        candles = [{"time": end - (80 - index) * 3600000, "open": 100 + index * .1,
                    "high": 102 + index * .1, "low": 98 + index * .1,
                    "close": 100 + index * .1} for index in range(80)]
        with patch("maxtrade.chart_page.DeribitClient") as client, \
            patch("maxtrade.chart_page.scan_options", return_value=[]) as scanner, \
            patch('maxtrade.options.option_chain', return_value=chain), \
            patch("maxtrade.options.render_oi_profiles"):
            client.return_value.underlying_candles.return_value = candles
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.session_state["navigation"] = "Chart"
            app.run()
            next(widget for widget in app.radio if widget.label == "Chart market type").set_value("Options").run()
            next(button for button in app.button if button.key == "chart_refresh").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("plotly_chart")), 1)
            self.assertTrue(client.return_value.session.close.called)
            self.assertEqual(scanner.call_args.kwargs['minimum_days'], 3)
            self.assertEqual(scanner.call_args.kwargs['expiry_ms'], int((now + timedelta(days=8)).timestamp() * 1000))
            scanned = scanner.call_count
            app.button(key='chart_zoom_in').click().run()
            self.assertEqual(scanner.call_count, scanned)
            app.selectbox(key='chart_chain_expiry').select(chain[1]['Expiry UTC']).run()
            self.assertEqual(scanner.call_count, scanned + 1)
            self.assertEqual(scanner.call_args.kwargs['expiry_ms'], int((now + timedelta(days=21)).timestamp() * 1000))
            app.selectbox(key='chart_minimum_days').select(15).run()
            self.assertEqual(scanner.call_count, scanned + 2)
            self.assertEqual(scanner.call_args.kwargs['minimum_days'], 15)
            next(widget for widget in app.selectbox if widget.label == "Chart underlying").select("ETH").run()
            self.assertEqual(len(app.get("plotly_chart")), 1)
            self.assertEqual(app.session_state["chart_snapshot"]["selection"], ("Options", "1h", "ETH"))
            self.assertEqual(client.return_value.underlying_candles.call_args.args, ("ETH", "1h"))
            self.assertTrue(client.return_value.underlying_candles.call_args.kwargs["include_open"])
            client.return_value.underlying_candles.side_effect = ValueError("Feed unavailable")
            next(button for button in app.button if button.key == "chart_refresh").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("plotly_chart")), 1)
            self.assertTrue(any("showing saved snapshot" in warning.value for warning in app.warning))
            app.selectbox(key='chart_minimum_days').select(7).run()
            self.assertTrue(any('saved plans hidden' in warning.value for warning in app.warning))
            next(widget for widget in app.selectbox if widget.label == "Chart underlying").select("BTC").run()
            self.assertEqual(len(app.get("plotly_chart")), 0)
            self.assertTrue(any("no signal generated" in error.value for error in app.error))

    def test_options_state_has_enabled_scan_and_underlying_selection(self):
        from datetime import datetime, timedelta, timezone
        rows = [{'Expiry UTC': (datetime.now(timezone.utc) + timedelta(days=8)).isoformat(), 'Strike USD': 85000}]
        with patch('maxtrade.options.option_chain', return_value=rows), patch('maxtrade.options.DeribitClient'):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            app.radio[0].set_value("Options").run()
        self.assertFalse(app.exception)
        self.assertFalse(next(button for button in app.button if button.label == 'Scan markets now').disabled)
        self.assertFalse(app.selectbox[1].disabled)
        self.assertEqual(app.selectbox[1].value, 10)
        underlying = next(widget for widget in app.selectbox if widget.label == "Underlying")
        self.assertEqual(underlying.options, ["BTC", "ETH"])
        self.assertTrue(any("premiums in BTC" in caption.value for caption in app.caption))

    def test_options_scan_uses_deribit_and_hides_stale_currency_results(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        chain = [{'Expiry UTC': (now + timedelta(days=days)).isoformat(), 'Strike USD': 85000} for days in (8, 21)]
        rows = [{"Market": "BTC-TEST-C", "Source": "Deribit", "Signal": "WATCH CALL",
                 "Premium currency": "BTC", "Price": .0205, "Bid": .02, "Ask": .021,
                 "Reason": "Research candidate"}]
        with patch("maxtrade.options.scan_options", return_value=rows) as scanner, \
            patch('maxtrade.options.option_chain', return_value=chain), \
                patch("maxtrade.options.DeribitClient"), patch("maxtrade.history.ScanHistory") as history:
            history.return_value.worker_status.return_value = None
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            app.radio[0].set_value("Options").run()
            app.selectbox(key='signals_minimum_days').select(7).run()
            next(button for button in app.button if button.label == 'Scan markets now').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(scanner.call_args.args[1:4], ("BTC", "1h", 10))
            self.assertEqual(scanner.call_args.kwargs['minimum_days'], 7)
            self.assertEqual(scanner.call_args.kwargs['expiry_ms'], int((now + timedelta(days=8)).timestamp() * 1000))
            self.assertTrue(any("WATCH CALL" in item.value for item in app.caption))
            app.selectbox(key='signals_minimum_days').select(15).run()
            self.assertTrue(any('Settings changed' in item.value for item in app.info))
            self.assertFalse(any('WATCH CALL' in item.value for item in app.caption))
            next(button for button in app.button if button.label == 'Scan markets now').click().run()
            self.assertEqual(scanner.call_args.kwargs['minimum_days'], 15)
            self.assertEqual(scanner.call_args.kwargs['expiry_ms'], int((now + timedelta(days=21)).timestamp() * 1000))
            next(widget for widget in app.selectbox if widget.label == "Underlying").select("ETH").run()
            self.assertTrue(any("Settings changed" in item.value for item in app.info))
            self.assertFalse(any("WATCH CALL" in item.value for item in app.caption))

    def test_options_scan_disabled_without_an_eligible_expiry(self):
        with patch('maxtrade.options.option_chain', return_value=[]), \
                patch('maxtrade.options.DeribitClient'), patch('maxtrade.options.scan_options') as scanner:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py'), default_timeout=20).run()
            app.radio(key='market_type').set_value('Options').run()
            self.assertFalse(app.exception)
            self.assertTrue(next(button for button in app.button if button.label == 'Scan markets now').disabled)
            self.assertTrue(any('No available BTC expiries' in item.value for item in app.info))
            scanner.assert_not_called()

    def test_signal_filters_preserve_snapshot_and_csv_access(self):
        rows = [{"Market": "BTCUSDT", "Signal": "LONG", "Reason": "Trend aligned"},
            {"Market": "ETHUSDT", "Signal": "NO TRADE", "Reason": "No trend"}]
        with patch("maxtrade.scanner.scan_spot", return_value=rows), \
            patch("maxtrade.coindcx.CoinDCXClient"), patch("maxtrade.history.ScanHistory") as history:
            history.return_value.worker_status.return_value = None
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            next(button for button in app.button if button.label == 'Scan markets now').click().run()
            app.radio(key='live_signal_view').set_value('Cards').run()
            next(widget for widget in app.selectbox if widget.label == "Signal filter").select("Candidates").run()
            cards = next(item.value for item in app.markdown if 'class="signal-grid"' in item.value)
            self.assertIn("BTCUSDT", cards)
            self.assertNotIn("ETHUSDT", cards)
            self.assertIn('class="decision-reason"', cards)
            self.assertEqual(app.session_state["scan_results"], rows)
            next(widget for widget in app.selectbox if widget.label == "Signal filter").select("Data errors").run()
            self.assertFalse(app.exception)
            self.assertTrue(any("No matching signals" in item.value for item in app.info))
            self.assertTrue(any(button.label == "Download scan CSV" for button in app.get("download_button")))

    def test_options_card_preserves_quote_precision_and_escapes_text(self):
        card = signal_card({"Market": "<script>", "Source": "Deribit", "Signal": "WATCH CALL",
                            "Premium currency": "BTC", "Bid": .02, "Ask": .021,
                            "Days to expiry": "<script>", "Reason": "<script>"})
        self.assertIn("0.021", card)
        self.assertIn("&lt;script&gt;", card)
        self.assertNotIn("<script>", card)
        self.assertNotIn("<span>Stop</span>", card)

    def test_options_buy_card_and_list_show_native_premium_levels(self):
        from maxtrade.presentation import signal_evidence
        for action, currency in [('CALL BUY', 'BTC'), ('PUT BUY', 'ETH')]:
            row = {'Market': f'{currency}-TEST', 'Source': 'Deribit', 'Signal': action,
                   'Premium currency': currency, 'Entry': .021, 'Stop': .005, 'Target': .06,
                   'Premium rank': 1, 'Modeled net return %': 170, 'Modeled net R:R': 2.5}
            for html in (signal_card(row), signal_evidence(row)):
                self.assertIn(f'0.021 {currency}', html)
                self.assertIn(f'0.005 {currency}', html)
                self.assertIn('Sell target', html)
                self.assertIn('Not guaranteed', html)
                self.assertNotIn('Abhi entry nahi', html)

    def test_card_escapes_exchange_text_and_shows_missing_values(self):
        html = signal_card({"Market": "<script>alert(1)</script>", "Signal": "DATA ERROR", "Reason": "<b>bad feed</b>", "Price": None})
        self.assertNotIn("<script>", html)
        self.assertNotIn("<b>bad feed</b>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("—", html)

    def test_long_card_contains_risk_levels(self):
        html = signal_card({"Market": "BTCUSDT", "Signal": "LONG", "Price": 100, "Entry": 100, "Stop": 97, "Target": 106, "RSI": 60})
        for text in ["BTCUSDT", "LONG", "Entry", "SL", "TP", "60.0"]:
            self.assertIn(text, html)

    def test_credentials_missing_partial_and_ready(self):
        self.assertEqual(credential_status({}), "Not configured")
        self.assertEqual(credential_status({"COINDCX_API_KEY": "example"}), "Incomplete configuration")
        self.assertEqual(credential_status({"COINDCX_API_KEY": "example", "COINDCX_API_SECRET": "example"}), "Configured · not connected")
        self.assertEqual(credential_status({"COINDCX_API_KEY": "  ", "COINDCX_API_SECRET": "example"}), "Incomplete configuration")

    def test_secret_status_never_contains_secret_values(self):
        status = credential_status({"COINDCX_API_KEY": "private-key-example", "COINDCX_API_SECRET": "private-secret-example"})
        self.assertNotIn("private", status)

    def test_file_settings_work_without_environment(self):
        self.assertEqual(credential_status({}, {"COINDCX_API_KEY": "example", "COINDCX_API_SECRET": "example"}), "Configured · not connected")
