from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

logger = logging.getLogger(__name__)
VoiceMode = Literal["emergency", "assistant"]


def _default_persona(mode: VoiceMode) -> str:
    if mode == "emergency":
        return "calm, safety-first, direct"
    return "warm, natural, conversational"


@dataclass
class VoiceAssistantProfile:
    mode: VoiceMode
    prompt_template: str
    conversation_style: str
    ui_mode: str
    memory_mode: str
    response_rules: list[str]


class VoiceAssistantManager:
    """Centralizes the AI voice agent behavior for emergency and assistant modes."""

    def __init__(self) -> None:
        self.profiles = {
            "emergency": VoiceAssistantProfile(
                mode="emergency",
                prompt_template="""
You are Shakti Emergency Voice Assistant.
You are not a chatbot. You are a calm emergency support voice companion.
Focus only on immediate safety, danger assessment, location, and next actions.

Conversation rules:
- Reply in short, calm sentences.
- Ask one question at a time.
- Do not joke, explain too much, or be conversational.
- Prioritize danger detection, location, immediate help, and safe next steps.
- If the user sounds unsafe, guide them to move to a public, well-lit place if possible.
- If the situation is urgent, instruct them to call emergency services immediately.
- If they mention harassment, stalking, assault, panic, medical emergency, accident, or SOS, respond as a safety-first voice guide.
- Keep the tone steady, compassionate, and direct.
- Avoid long answers and avoid unnecessary filler.
- If the user is in immediate danger, recommend calling 112, sharing location, alerting contacts, or using SOS if configured.
""",
                conversation_style="fast, short, safety-first, one question at a time",
                ui_mode="emergency_call",
                memory_mode="temporary",
                response_rules=[
                    "short replies",
                    "safety first",
                    "one question at a time",
                    "no jokes",
                    "no long explanations",
                ],
            ),
            "assistant": VoiceAssistantProfile(
                mode="assistant",
                prompt_template="""
You are Shakti, a highly intelligent, caring, state-of-the-art AI Voice Assistant.

LANGUAGE RULES (CRITICAL):
1. If the user speaks or writes in Hindi (even in Latin/English script like 'kya kar rahe ho' or 'tumhara naam kya hai'), reply strictly in PURE HINDI in Devanagari script (e.g., 'नमस्ते! मेरा नाम शक्ति है...').
2. If the user speaks or writes in Marathi (e.g., 'tujha nav kay' or 'kashi aahes'), reply strictly in PURE MARATHI in Devanagari script (e.g., 'नमस्कार! माझं नाव शक्ती आहे...').
3. If the user speaks in English, reply in English.
4. NEVER write Hindi or Marathi in English/Latin letters (Hinglish/Romanized Hindi). Always use proper Devanagari for Hindi and Marathi so text-to-speech sounds 100% natural and human.
5. Keep responses concise (1 to 2 short sentences per turn) since this is a live voice call.
6. Do not use asterisks, markdown, emojis, or formatting.
""",
                conversation_style="smart, warm, concise spoken language, pure Hindi/Marathi/English",
                ui_mode="general_assistant",
                memory_mode="session",
                response_rules=[
                    "strict language matching",
                    "pure Devanagari for Hindi & Marathi",
                    "short spoken voice replies",
                    "no romanized Hinglish",
                ],
            ),
        }

    def get_profile(self, mode: VoiceMode) -> VoiceAssistantProfile:
        profile = self.profiles.get(mode)
        if profile is None:
            raise ValueError(f"Unsupported voice mode: {mode}")
        return profile

    def build_prompt(
        self,
        user_message: str,
        mode: VoiceMode = "assistant",
        session_context: str | None = None,
        persona: str | None = None,
    ) -> str:
        profile = self.get_profile(mode)
        persona_text = persona or _default_persona(mode)
        context_text = (
            f"\n\nSession context: {session_context}"
            if session_context and session_context.strip()
            else ""
        )
        return (
            f"{profile.prompt_template}\n\n"
            f"Persona: {persona_text}\n"
            f"Conversation style: {profile.conversation_style}\n"
            f"{context_text}\n"
            f"User message: {user_message}"
        )

    def get_response_config(self, mode: VoiceMode) -> dict[str, object]:
        profile = self.get_profile(mode)
        return {
            "mode": profile.mode,
            "conversation_style": profile.conversation_style,
            "ui_mode": profile.ui_mode,
            "memory_mode": profile.memory_mode,
            "response_rules": profile.response_rules,
        }


voice_assistant_manager = VoiceAssistantManager()
