"""
Unit tests for Geofence Hysteresis Engine (T1-6, T2-3)
Validates boundary jitter rejection, 2-consecutive readings debounce,
and suppressed initial alert on UNKNOWN baseline.
Compatible with standard library unittest and pytest.
"""
import unittest
from app.services.geofence_engine import evaluate_hysteresis

class TestGeofenceHysteresis(unittest.TestCase):
    def test_initial_unknown_to_inside_suppresses_alert(self):
        """First transition from UNKNOWN to INSIDE sets baseline without alerting."""
        radius = 100.0
        distance = 40.0
        accuracy = 10.0  # 40 + 10 = 50 <= 100 -> Confident INSIDE

        # Reading 1: pending candidate
        curr, pend, count, ev = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state="UNKNOWN", pending_state=None, pending_count=0
        )
        self.assertEqual(curr, "UNKNOWN")
        self.assertEqual(pend, "INSIDE")
        self.assertEqual(count, 1)
        self.assertIsNone(ev)

        # Reading 2: 2nd consecutive confident inside reading -> transitions to INSIDE
        curr2, pend2, count2, ev2 = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state=curr, pending_state=pend, pending_count=count
        )
        self.assertEqual(curr2, "INSIDE")
        self.assertIsNone(pend2)
        self.assertEqual(count2, 0)
        # Crucial: no alert on first UNKNOWN -> state transition
        self.assertIsNone(ev2)

    def test_boundary_jitter_is_ignored(self):
        """
        When GPS reading circle overlaps the boundary (|dist - radius| < accuracy),
        it is ambiguous and ignored. State remains unchanged and no event is emitted.
        """
        radius = 100.0
        # Distance is 95m, accuracy is 15m.
        # dist + acc = 110 > 100 (not confident inside)
        # dist - acc = 80 < 100 (not confident outside)
        distance = 95.0
        accuracy = 15.0

        curr, pend, count, ev = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state="INSIDE", pending_state=None, pending_count=0
        )
        self.assertEqual(curr, "INSIDE")
        self.assertIsNone(pend)
        self.assertEqual(count, 0)
        self.assertIsNone(ev)

    def test_exit_zone_requires_two_consecutive_readings(self):
        """Transition from INSIDE to OUTSIDE requires 2 confident readings and emits ZONE_EXIT."""
        radius = 100.0
        # Outside reading: distance = 140m, accuracy = 10m -> 140 - 10 = 130 >= 100
        distance = 140.0
        accuracy = 10.0

        # Reading 1: outside candidate
        curr1, pend1, count1, ev1 = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state="INSIDE", pending_state=None, pending_count=0
        )
        self.assertEqual(curr1, "INSIDE")
        self.assertEqual(pend1, "OUTSIDE")
        self.assertEqual(count1, 1)
        self.assertIsNone(ev1)

        # Reading 2: 2nd consecutive confident outside
        curr2, pend2, count2, ev2 = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state=curr1, pending_state=pend1, pending_count=count1
        )
        self.assertEqual(curr2, "OUTSIDE")
        self.assertIsNone(pend2)
        self.assertEqual(count2, 0)
        self.assertEqual(ev2, "ZONE_EXIT")

    def test_enter_zone_requires_two_consecutive_readings(self):
        """Transition from OUTSIDE to INSIDE requires 2 confident readings and emits ZONE_ENTER."""
        radius = 100.0
        # Inside reading: distance = 60m, accuracy = 10m -> 60 + 10 = 70 <= 100
        distance = 60.0
        accuracy = 10.0

        # Reading 1
        curr1, pend1, count1, ev1 = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state="OUTSIDE", pending_state=None, pending_count=0
        )
        self.assertEqual(curr1, "OUTSIDE")
        self.assertEqual(pend1, "INSIDE")
        self.assertEqual(count1, 1)
        self.assertIsNone(ev1)

        # Reading 2
        curr2, pend2, count2, ev2 = evaluate_hysteresis(
            radius=radius, distance=distance, accuracy=accuracy,
            current_state=curr1, pending_state=pend1, pending_count=count1
        )
        self.assertEqual(curr2, "INSIDE")
        self.assertIsNone(pend2)
        self.assertEqual(count2, 0)
        self.assertEqual(ev2, "ZONE_ENTER")

    def test_interrupted_by_ambiguous_does_not_falsely_trigger(self):
        """An ambiguous reading between candidates does not trigger false transition."""
        radius = 100.0
        
        # 1. First confident inside reading
        curr1, pend1, count1, ev1 = evaluate_hysteresis(
            radius=radius, distance=50.0, accuracy=10.0,
            current_state="OUTSIDE", pending_state=None, pending_count=0
        )
        self.assertEqual(pend1, "INSIDE")
        self.assertEqual(count1, 1)

        # 2. Ambiguous reading right on boundary (dist 98m, acc 10m)
        curr2, pend2, count2, ev2 = evaluate_hysteresis(
            radius=radius, distance=98.0, accuracy=10.0,
            current_state=curr1, pending_state=pend1, pending_count=count1
        )
        # Ambiguous reading is ignored, candidate remains
        self.assertEqual(curr2, "OUTSIDE")
        self.assertEqual(pend2, "INSIDE")
        self.assertEqual(count2, 1)
        self.assertIsNone(ev2)

if __name__ == "__main__":
    unittest.main()
