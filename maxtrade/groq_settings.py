"""Owner dashboard controls for a session-only Groq credential."""

from collections.abc import Mapping
from typing import Any

import streamlit as st

from maxtrade.groq_ai import DEFAULT_MODEL, GroqConfig, groq_config, review_groq


SESSION_CONFIG = '_groq_session_config'
KEY_INPUT = '_groq_key_input'
NOTICE = '_groq_notice'


def session_groq_config() -> GroqConfig | None:
    return st.session_state.get(SESSION_CONFIG)


def save_session_key() -> None:
    key = st.session_state.get(KEY_INPUT, '').strip()
    st.session_state[KEY_INPUT] = ''
    try:
        config = groq_config({'GROQ_API_KEY': key, 'GROQ_MODEL': DEFAULT_MODEL}, environment={})
        if config is None:
            raise ValueError('Missing key')
    except ValueError:
        st.session_state[NOTICE] = (False, 'Enter a valid Groq API key.')
        return
    st.session_state[SESSION_CONFIG] = config
    st.session_state[NOTICE] = (True, 'Key set for this session. Test the connection below.')


def clear_session_key() -> None:
    st.session_state.pop(SESSION_CONFIG, None)
    st.session_state[KEY_INPUT] = ''
    st.session_state[NOTICE] = (True, 'Session key cleared.')


def render_groq_settings(secrets: Mapping[str, Any]) -> None:
    st.markdown('#### Groq evidence review')
    st.caption('Manual research only. This key is not saved permanently and is unavailable to background workers.')
    with st.form('groq_session_credentials'):
        st.text_input('Groq API key', type='password', key=KEY_INPUT, max_chars=256,
                      placeholder='Paste your Groq API key')
        st.form_submit_button('Use key for this session', on_click=save_session_key)
    notice = st.session_state.pop(NOTICE, None)
    if notice:
        (st.success if notice[0] else st.warning)(notice[1])

    config = session_groq_config()
    if config is not None:
        st.button('Clear session key', on_click=clear_session_key)
    else:
        try:
            config = groq_config(secrets)
        except ValueError as error:
            st.warning(str(error))
    if config is None:
        st.info(f'Groq not connected · default model: {DEFAULT_MODEL}')
    else:
        st.caption(f'Model: {config.model}')
    if st.button('Test Groq connection', key='groq_test', disabled=config is None) and config is not None:
        try:
            with st.spinner('Checking Groq model...'):
                review_groq(config, {'product': 'CONNECTION TEST', 'symbol': 'NONE', 'evidence': []})
            st.success('Groq connection verified. No trade was submitted.')
        except ValueError:
            st.error('Groq connection failed. Check key access, model and quota.')
