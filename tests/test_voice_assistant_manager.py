import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.voice_assistant_manager import VoiceAssistantManager


@pytest.mark.parametrize(
    ("mode", "expected_keywords"),
    [
        ("emergency", ["safety", "short", "one question at a time"]),
        ("assistant", ["natural conversation", "Gemini", "remember previous"]),
    ],
)
def test_manager_selects_mode_specific_prompt(mode, expected_keywords):
    manager = VoiceAssistantManager()

    prompt = manager.build_prompt("I need help", mode=mode)

    for keyword in expected_keywords:
        assert keyword.lower() in prompt.lower()


def test_manager_includes_session_context_and_persona():
    manager = VoiceAssistantManager()

    prompt = manager.build_prompt(
        "I am walking home",
        mode="assistant",
        session_context="User is walking home after work and wants a calm conversation.",
        persona="warm, reassuring, and natural",
    )

    assert "User is walking home after work and wants a calm conversation." in prompt
    assert "warm, reassuring, and natural" in prompt.lower()
