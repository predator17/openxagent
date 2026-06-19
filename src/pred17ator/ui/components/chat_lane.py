"""ChatLane organism — human-feedback conversation lane (Doc #5 §6.3).

Renders a vertical list of chat messages using ``st.chat_message(role)``
for each entry, with an optional agent monogram for assistant messages.
A ``st.chat_input`` composer is always rendered at the bottom.  When the
message list is empty a muted ``"No messages yet"`` placeholder is shown.

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.3 (ChatLane)
    - Doc #5 §5.1 (accent colours for monogram)
    - TASK-026 Phase B continued
"""

from __future__ import annotations

from typing import Any

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Composer placeholder text (Doc #5 §6.3).
_COMPOSER_PLACEHOLDER: str = "Type feedback\u2026"

# Empty-lane placeholder text.
_EMPTY_PLACEHOLDER: str = "No messages yet"

# Default role when a message omits it.
_DEFAULT_ROLE: str = "assistant"


def render_chat_lane(messages: list[dict[str, Any]]) -> None:
    """Render a conversation lane with message bubbles and a composer.

    Each message dict is expected to contain ``role`` (``"user"`` or
    ``"assistant"``) and ``content``.  An optional ``agent_name`` adds a
    coloured monogram + name badge to the message bubble.

    When *messages* is empty a muted placeholder is rendered, but the
    composer is still shown so the human can start typing.

    Args:
        messages: List of message dicts with ``role``, ``content``, and
            optional ``agent_name`` keys.

    References:
        Doc #5 §6.3 (ChatLane), §5.1 (accent colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    _log.debug("render_chat_lane", count=len(messages))

    if not messages:
        st.markdown(
            f'<span style="color:'
            f'{DesignTokens.COLOR_TEXT_MUTED};font-style:italic;">'
            f"{_EMPTY_PLACEHOLDER}</span>",
            unsafe_allow_html=True,
        )
    else:
        for msg in messages:
            role = str(msg.get("role", _DEFAULT_ROLE))
            content = str(msg.get("content", ""))
            agent_name = msg.get("agent_name")
            with st.chat_message(role):
                if agent_name:
                    _render_agent_message(str(agent_name), content)
                else:
                    st.markdown(content)

    # Composer input — wired to session_state (TASK-026 wiring fix).
    user_input = st.chat_input(_COMPOSER_PLACEHOLDER)
    if user_input and user_input.strip():
        messages.append({"role": "user", "content": user_input.strip()})
        st.session_state["chat_messages"] = messages
        st.rerun()


def _render_agent_message(agent_name: str, content: str) -> None:
    """Render an assistant message with a monogram and agent name.

    The monogram is the first letter of *agent_name* in a small violet
    circle, followed by the full agent name and the message content.

    Args:
        agent_name: Display name of the originating agent.
        content: Message body text.

    References:
        Doc #5 §6.3 (ChatLane agent monogram), §5.1 (violet accent).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    monogram = agent_name[0].upper() if agent_name else "?"
    st.markdown(
        f'<span class="chat-monogram" '
        f'style="display:inline-flex;align-items:center;'
        f"justify-content:center;width:20px;height:20px;"
        f"border-radius:50%;background:"
        f"{DesignTokens.COLOR_ACCENT_VIOLET};"
        f"color:{DesignTokens.COLOR_BG_CANVAS};"
        f'font-weight:600;font-size:11px;">{monogram}</span> '
        f'<span style="color:'
        f'{DesignTokens.COLOR_ACCENT_VIOLET};font-weight:600;">'
        f"{agent_name}</span><br>{content}",
        unsafe_allow_html=True,
    )
