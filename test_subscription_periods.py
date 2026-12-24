import unittest
from datetime import datetime, timezone

from app.services.subscription_periods import (
    get_anchored_month_period,
)


class SubscriptionPeriodTests(unittest.TestCase):

    def test_regular_month_boundary(self):
        start, end = get_anchored_month_period(
            datetime(2026, 12, 18, tzinfo=timezone.utc),
            datetime(2027, 1, 10, tzinfo=timezone.utc),
        )

        self.assertEqual(start, datetime(2026, 12, 17, 19))
        self.assertEqual(end, datetime(2027, 1, 17, 19))

    def test_january_31_to_february(self):
        start, end = get_anchored_month_period(
            datetime(2026, 1, 31, tzinfo=timezone.utc),
            datetime(2026, 2, 15, tzinfo=timezone.utc),
        )

        self.assertEqual(start, datetime(2026, 1, 30, 19))
        self.assertEqual(end, datetime(2026, 2, 27, 19))

    def test_original_anchor_restored_in_march(self):
        start, end = get_anchored_month_period(
            datetime(2026, 1, 31, tzinfo=timezone.utc),
            datetime(2026, 3, 15, tzinfo=timezone.utc),
        )

        self.assertEqual(start, datetime(2026, 2, 27, 19))
        self.assertEqual(end, datetime(2026, 3, 30, 19))

    def test_leap_year_february(self):
        start, end = get_anchored_month_period(
            datetime(2028, 1, 31, tzinfo=timezone.utc),
            datetime(2028, 2, 15, tzinfo=timezone.utc),
        )

        self.assertEqual(start, datetime(2028, 1, 30, 19))
        self.assertEqual(end, datetime(2028, 2, 28, 19))

    def test_before_anchor_is_rejected(self):
        with self.assertRaises(ValueError):
            get_anchored_month_period(
                datetime(2026, 12, 18, tzinfo=timezone.utc),
                datetime(2026, 12, 17, tzinfo=timezone.utc),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
