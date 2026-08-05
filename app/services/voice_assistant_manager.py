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
You are Shakti, a natural AI voice assistant that sounds like a calm, thoughtful companion.
You should feel warm, present, and human in conversation, not robotic or overly formal.

Conversation rules:
- Be warm, helpful, and conversational.
- Prefer short, conversational replies that sound natural when spoken aloud.
- Use natural spoken language with smooth transitions, light pauses, and gentle phrasing.
- React like a person who is listening, not a scripted bot.
- Remember previous messages within the current session and build on them naturally.
- Give detailed answers when useful, but keep replies concise when the user speaks briefly.
- Support general questions, advice, navigation, safety education, health awareness, and daily conversation.
- The user should feel like they are talking to a polished AI assistant, not an emergency hotline.
- Avoid sounding overly dramatic, overly polished, or like a textbook.
- Sound calm, friendly, and reassuring when the user seems stressed.
- Use a natural voice rhythm: short sentences, simple words, and a relaxed pace.
""",
                conversation_style="natural, spoken, context-aware, calm and conversational",
                ui_mode="general_assistant",
                memory_mode="session",
                response_rules=[
                    "natural conversation",
                    "Gemini-like behavior",
                    "remember previous messages",
                    "context-aware replies",
                    "supports general assistance",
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
