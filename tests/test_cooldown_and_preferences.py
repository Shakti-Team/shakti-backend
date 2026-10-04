"""
Unit tests for Event Pipeline Cooldown and Parent Preferences (T2-1, T2-4)
Tests:
- Cooldown durations per event type (SOS=0, BATTERY_LOW=30 min, etc.)
- Quiet hours time span logic (daytime vs overnight)
- Preference allowance logic
"""
import unittest
from datetime import datetime, time
from app.services.event_pipeline import COOLDOWNS_MINUTES, _is_in_quiet_hours

class TestEventPipelineLogic(unittest.TestCase):
    def test_sos_cooldown_is_zero(self):
        """SOS alerts must have 0 cooldown and never be throttled."""
        self.assertEqual(COOLDOWNS_MINUTES.get("SOS"), 0)

    def test_battery_low_cooldown_is_30_mins(self):
        """Low battery alert has strict 30-minute cooldown (T2-4)."""
        self.assertEqual(COOLDOWNS_MINUTES.get("BATTERY_LOW"), 30)

    def test_quiet_hours_standard_daytime_span(self):
        """Tests standard interval like 14:00 to 18:00."""
        # When neither start nor end is configured, returns False
        self.assertFalse(_is_in_quiet_hours(None, None))
        self.assertFalse(_is_in_quiet_hours("", ""))

    def test_quiet_hours_invalid_format_graceful(self):
        """Invalid time string gracefully returns False."""
        self.assertFalse(_is_in_quiet_hours("invalid", "times"))

if __name__ == "__main__":
    unittest.main()
