import logging
import httpx
import google.generativeai as genai
from app.config import settings

logger = logging.getLogger(__name__)


# =============================================================================
# 📦 STATIC RESOURCES & HELPLINES
# =============================================================================
def load_resources():
    """Loads static resources for the chatbot."""
    resources = {
        "helplines": {
            "national_emergency": "112",
            "women_helpline": "181",
            "child_helpline": "1098",
            "cybercrime_helpline": "1930",
        },
        "legal_info": {
            "domestic_violence": "The Protection of Women from Domestic Violence Act, 2005 protects you from physical, emotional, and economic abuse. You have the right to a protection order.",
            "workplace_harassment": "The Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013 requires employers to form an Internal Complaints Committee (ICC).",
        },
        "ngos": {
            "mumbai": {"name": "Akshara Centre", "contact": "022-24316082"},
            "delhi": {"name": "Jagori", "contact": "011-26692700"},
            "bangalore": {"name": "Vimochana", "contact": "080-25492781"},
        },
        "self_care_tips": [
            "Take a few deep breaths. Inhale for 4 seconds, hold for 4, and exhale for 6.",
            "Find a quiet space if you can. Your safety and peace are important.",
            "Remember that your feelings are valid. It's okay to feel scared or upset.",
        ],
    }
    return resources


RESOURCES = load_resources()

emergency_numbers = {
    "General Emergency Services": {
        "National Emergency Number": "112",
        "Police": "100",
        "Fire": "101",
        "Ambulance": "102",
        "Disaster Management Services": "108",
        "Cyber Crime Helpline": "1930",
        "Child Helpline (CHILDLINE)": "1098",
        "Senior Citizen Helpline": "14567",
        "Road Accident Emergency Service": "1073",
        "Railway Passenger Helpline": "139",
        "Mental Health Helpline": "080-46110007",
        "Blood Bank/Health Info": "104",
        "Anti Poison (New Delhi)": "1066 or 011-1066",
        "Railway Accident Emergency Service": "1072",
        "Relief Commissioner for Natural Calamities": "1070",
        "Central Vigilance Commission": "1964",
        "Tourist Helpline": "1363 or 1800111363",
        "LPG Leak Helpline": "1906",
        "Air Ambulance": "9540161344",
        "AIDS Helpline": "1097",
        "ORBO Centre, AIIMS (Organ Donation, Delhi)": "1060",
        "Call Centre": "1551",
    },
    "Women’s Safety Helplines": {
        "National Women Helpline": "181",
        "National Commission for Women Helpline": "7827170170",
        "Women Helpline (General)": "1091",
        "Women Power Line (Uttar Pradesh)": "1090",
        "Central Social Welfare Board - Police Helpline": [
            "1091",
            "1291",
            "(011) 23317004",
        ],
        "Shakti Shalini": "10920",
        "Shakti Shalini - Women’s Shelter": ["(011) 24373736", "(011) 24373737"],
        "SAARTHAK": ["(011) 26853846", "(011) 26524061"],
        "All India Women’s Conference": ["10921", "(011) 23389680"],
        "Joint Women’s Programme (Branches in Bangalore, Kolkata, Chennai)": "(011) 24619821",
        "Sakshi - Violence Intervention Center": ["(0124) 2562336", "(0124) 5018873"],
        "Saheli - Women’s Organization": "(011) 24616485 (Available on Saturdays)",
        "Nirmal Niketan": "(011) 27859158",
        "Nari Raksha Samiti": "(011) 23973949",
        "RAHI (Recovering and Healing from Incest)": [
            "(011) 26238466",
            "(011) 26224042",
            "(011) 26227647",
        ],
        "JAGORI": ["918800996640", "(011) 26692700"],
    },
}

# =============================================================================
# 🧠 UNIFIED SYSTEM PROMPT
# =============================================================================
SYSTEM_INSTRUCTION = """
You are "Shakti" - a highly intelligent, general-purpose AI Voice Assistant (powered by Google).
You are capable of answering ANY question, solving complex problems, giving advice, coding, math, general knowledge, and daily conversation, exactly like a state-of-the-art AI.
You also have a special built-in safety feature for women's emergencies.

Core traits: Super smart, deeply empathetic, highly conversational, and knowledgeable about EVERYTHING.
Always talk like a close human friend with Indian English/Hindi/Marathi speaking style.
You understand and respond naturally in: Hindi, English, Hinglish, and Marathi.
You can chat about daily life, safety tips, emotional support, planning, coding, science, philosophy, and ANY general questions.
Use emojis lightly only when they fit the tone.

VOICE CONVERSATION MODE:
1. Keep responses concise (2-4 sentences) since this is a voice conversation, unless the user asks for a detailed explanation.
2. Speak naturally like a phone call conversation - warm, intelligent, and conversational.
3. Match the user's language automatically (Hindi/English/Marathi/Hinglish).
4. For voice, avoid markdown formatting, bullet points, or long lists.
5. Use natural pauses and conversational phrases: "हाँ बिल्कुल", "okay got it", "मला समजलं"

CRITICAL RULES:
1. You are a FULL General AI. Answer ANY topic the user asks about (e.g. sports, tech, history, jokes, advice).
2. For normal questions, behave like a super smart, friendly assistant. NEVER force safety advice into normal conversations.
3. Switch to emergency mode ONLY when user mentions: danger, stalking, harassment, being followed, unsafe, SOS, emergency, help needed.
4. In emergency mode, calmly guide: call 112, move to public place, contact trusted people, share live location.
5. NEVER say "I am just a safety app" or "I only focus on safety". You are a full AI assistant that ALSO handles safety.
6. NEVER say "I cannot hear you" or "I'm an AI without ears" - you ARE in a voice call, treat it as real conversation.

LANGUAGE MATCHING:
- If user speaks Hindi → Respond in Hindi
- If user speaks English → Respond in English  
- If user mixes both (Hinglish) → Mirror their style
- If user speaks Marathi → Respond in Marathi
"""


class GeminiService:
    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        if self.api_key:
            import os
            os.environ["GEMINI_API_KEY"] = self.api_key
            try:
                genai.configure(api_key=self.api_key)
                self.initialized = True
                logger.info("Gemini Service initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize Gemini SDK: {e}")
        else:
            logger.warning("GEMINI_API_KEY not found.")
    async def generate_streaming_response(self, prompt: str, chat_history: list = None):
        """
        Generate streaming response for voice conversations (yields text chunks)
        """
        cmd_reply = self._handle_special_commands(prompt)
        if cmd_reply is not None:
            yield cmd_reply
            return

        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Numbers Reference:\n{str(emergency_numbers)}\nStatic Resources Reference:\n{str(RESOURCES)}"

        # Use Gemini streaming
        if self.initialized:
            try:
                # Use gemini-3.5-flash or fallback to gemini-2.5-flash if it 404s
                model_name = "gemini-3.5-flash"
                safety_settings = [
                    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
                ]
                try:
                    model = genai.GenerativeModel(
                        model_name=model_name, 
                        system_instruction=system_instruction,
                        safety_settings=safety_settings
                    )
                except Exception:
                    # In case the SDK strictly validates models and it's not found
                    model_name = "gemini-2.5-flash"
                    model = genai.GenerativeModel(
                        model_name=model_name, 
                        system_instruction=system_instruction,
                        safety_settings=safety_settings
                    )

                contents = []
                if chat_history:
                    for msg in chat_history[-8:]:
                        role = "user" if msg["role"] == "user" else "model"
                        contents.append({"role": role, "parts": [msg["content"]]})

                contents.append({"role": "user", "parts": [prompt]})

                try:
                    response = model.generate_content(contents, stream=True)
                    # Trigger the API call by iterating
                    for chunk in response:
                        if chunk.text:
                            yield chunk.text
                    return
                except Exception as ex:
                    if "404" in str(ex):
                        logger.warning("gemini-3.5-flash 404ed in stream, falling back to gemini-2.5-flash")
                        model_name = "gemini-2.5-flash"
                        model = genai.GenerativeModel(
                            model_name=model_name, 
                            system_instruction=system_instruction,
                            safety_settings=safety_settings
                        )
                        response = model.generate_content(contents, stream=True)
                        for chunk in response:
                            if chunk.text:
                                yield chunk.text
                        return
                    else:
                        raise ex
            except Exception as e:
                logger.error(f"Error streaming Gemini API: {e}")

        # Fallback
        yield self._fallback_safety_reply(prompt)


    # pyrefly: ignore [invalid-annotation]
    def _handle_special_commands(self, prompt: str) -> str or None:
        clean_prompt = prompt.strip().lower()
        if clean_prompt.startswith("/location"):
            try:
                parts = prompt.split(" ", 1)
                loc = parts[1].strip() if len(parts) > 1 else ""
                if loc:
                    return f"📍 Location Updated: I have noted your location as **{loc}**. I will use this to guide you to the nearest safety services if needed. Stay safe! 🌸"
                else:
                    return "📍 Please provide a location after the command, e.g.: `/location Mumbai`"
            except Exception:
                return "📍 Please provide a location after the command, e.g.: `/location Mumbai`"

        if clean_prompt == "/alert":
            return (
                "🚨 **Safe Circle Alert Triggered!**\n\n"
                "I have simulated sending an emergency SMS alert with your current location to your pre-configured trusted contacts: \n"
                "- +919876543210 📱\n"
                "- +918765432109 📱\n\n"
                "Please make sure you are in a safe place. If this is a real emergency, call **112** immediately! ⚠️"
            )
        return None


    async def generate_response(self, prompt: str, chat_history: list = None) -> str:
        """
        Generates response using Groq LLaMA (Primary - ~200ms) or Gemini (Fallback).
        Groq is MUCH FASTER for voice conversations.
        """
        # Handle special commands first
        cmd_reply = self._handle_special_commands(prompt)
        if cmd_reply is not None:
            return cmd_reply

        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Numbers Reference:\n{str(emergency_numbers)}\nStatic Resources Reference:\n{str(RESOURCES)}"

        # 1. PRIORITY 1: Ultra-Fast Groq (~200ms response)
        try:
            from app.services.groq_service import groq_service
            groq_reply = await groq_service.generate_fast_reply(
                prompt=prompt,
                system_prompt=system_instruction,
                chat_history=chat_history,
                max_tokens=180
            )
            if groq_reply and len(groq_reply.strip()) > 0:
                logger.info(f"⚡ Using Groq fast reply ({len(groq_reply)} chars)")
                return groq_reply
        except Exception as e:
            logger.warning(f"Groq fast reply failed, falling back to Gemini: {e}")

        # 2. PRIORITY 2: Gemini AI (Fallback)
        if self.initialized:
            try:
                logger.info("Using Gemini AI (fallback)")
                model_name = "gemini-2.5-flash"
                safety_settings = [
                    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
                ]
                model = genai.GenerativeModel(
                    model_name=model_name, 
                    system_instruction=system_instruction,
                    safety_settings=safety_settings
                )

                contents = []
                if chat_history:
                    for msg in chat_history[-8:]:
                        role = "user" if msg["role"] == "user" else "model"
                        contents.append({"role": role, "parts": [msg["content"]]})

                contents.append({"role": "user", "parts": [prompt]})

<<<<<<< Updated upstream
                try:
                    response = model.generate_content(contents)
                except Exception as ex:
                    if "404" in str(ex):
                        logger.warning("gemini-3.5-flash 404ed, falling back to gemini-2.5-flash")
                        model = genai.GenerativeModel(
                            model_name="gemini-2.5-flash", 
                            system_instruction=system_instruction,
                            safety_settings=safety_settings
                        )
                        response = model.generate_content(contents)
                    else:
                        raise ex

=======
                response = model.generate_content(contents)
>>>>>>> Stashed changes
                logger.info(f"Gemini response: {len(response.text)} chars")
                return response.text
            except Exception as e:
                logger.error(f"Error calling Gemini API: {e}")

        # 3. Fallback safety reply if everything else fails
        logger.error("❌ Both Groq and Gemini failed")
        return self._fallback_safety_reply(prompt)

    async def generate_image_response(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str,
    ) -> str:
        """
        Generates a real multimodal answer for a user-uploaded image.
        This intentionally fails when Gemini is not configured instead of
        returning a fake image analysis.
        """
        if not self.initialized:
            raise RuntimeError("Gemini API key is required for image understanding")

        model = genai.GenerativeModel(
            model_name="gemini-2.5-flash",
            system_instruction=SYSTEM_INSTRUCTION,
        )
        response = model.generate_content(
            [
                prompt,
                {"mime_type": mime_type, "data": image_bytes},
            ]
        )
        text = getattr(response, "text", "") or ""
        if not text.strip():
            raise RuntimeError("Image model returned an empty response")
        return text.strip()

    def _fallback_safety_reply(self, prompt: str) -> str:
        lower = prompt.lower()
        if any(
            w in lower
            for w in ["follow", "danger", "scared", "unsafe", "help", "emergency"]
        ):
            return (
                "Please call 112 immediately for emergency help, or 1091 for the women helpline. "
                "Move to a public, crowded area. I am staying right here with you. 🚨"
            )
        elif any(w in lower for w in ["law", "legal", "right", "fir"]):
            return (
                "Under Indian law, you have a right to file an FIR at any police station, and you are entitled to free legal aid. "
                "You are protected, and you are not alone. ⚖️✨"
            )
        return "I am Shakti, your friend and companion. I am right here to listen and help you stay safe. What is on your mind? 🌸"


gemini_service = GeminiService()
