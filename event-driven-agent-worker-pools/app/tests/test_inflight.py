"""Unit tests for releasing in-progress messages on shutdown. Run: python3 -m unittest discover -s app/tests"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from inflight import InFlight  # noqa: E402  (no Google Cloud imports)


class FakeMessage:
    def __init__(self, message_id):
        self.message_id = message_id
        self.nacks = 0

    def nack(self):
        self.nacks += 1


class InFlightTest(unittest.TestCase):
    def test_release_nacks_messages_in_progress(self):
        tracker = InFlight()
        a, b, done = FakeMessage("a"), FakeMessage("b"), FakeMessage("done")
        for m in (a, b, done):
            self.assertTrue(tracker.add(m))
        tracker.remove(done)  # finished and acked before shutdown

        self.assertEqual(tracker.release(), 2)
        self.assertEqual((a.nacks, b.nacks, done.nacks), (1, 1, 0))
        self.assertTrue(tracker.closing)

    def test_messages_after_release_are_nacked_not_processed(self):
        tracker = InFlight()
        tracker.release()
        late = FakeMessage("late")
        self.assertFalse(tracker.add(late))
        self.assertEqual(late.nacks, 1)

    def test_release_twice_nacks_once(self):
        tracker = InFlight()
        m = FakeMessage("m")
        tracker.add(m)
        tracker.release()
        self.assertEqual(tracker.release(), 0)
        self.assertEqual(m.nacks, 1)


if __name__ == "__main__":
    unittest.main()
