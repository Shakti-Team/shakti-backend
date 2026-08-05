import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import WebSocketDisconnect

from app.routes import agent_call


class FakeWebSocket:
    def __init__(self, messages=None):
        self.messages = messages or []
        self.accepted = False
        self.sent = []
        self.closed = False

    async def accept(self):
        self.accepted = True

    async def receive_text(self):
        if self.messages:
            return self.messages.pop(0)
        raise WebSocketDisconnect()

    async def send_text(self, message):
        self.sent.append(message)

    async def close(self):
        self.closed = True


class AgentCallContextTests(unittest.TestCase):
    def test_websocket_turn_uses_persona_and_session_context(self):
        websocket = FakeWebSocket(messages=[
            json.dumps({
                "type": "user_speech",
                "content": "I feel unsafe",
                "voice_type": "female",
                "mode": "emergency",
                "persona": "calm and protective",
                "session_context": "user is walking home at night",
            })
        ])

        with patch.object(agent_call.gemini_service, "generate_response", new=AsyncMock(return_value="Stay calm.")) as mock_generate, \
             patch.object(agent_call.voice_service, "text_to_speech", new=AsyncMock(return_value=b"audio")):
            asyncio.run(agent_call.call_websocket(websocket))

        self.assertTrue(websocket.accepted)
        mock_generate.assert_awaited_once()
        prompt = mock_generate.await_args.args[0]
        self.assertIn("Persona: calm and protective", prompt)
        self.assertIn("Session context: user is walking home at night", prompt)

    def test_assistant_prompts_request_natural_spoken_style(self):
        prompt = agent_call.voice_assistant_manager.build_prompt(
            "How is the weather?",
            mode="assistant",
        )

        self.assertIn("natural spoken language", prompt.lower())
        self.assertIn("short, conversational replies", prompt.lower())


if __name__ == "__main__":
    unittest.main()
