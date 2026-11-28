"""Tests for safe demo-contact routing decisions."""

import os
import unittest
from unittest.mock import patch

from app.services.routing import get_demo_contact


class DemoRoutingTests(unittest.TestCase):
    def test_uncertain_category_has_no_automatic_contact(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(get_demo_contact("uncertain"))

    def test_no_clear_emergency_has_no_automatic_contact(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(get_demo_contact("no_clear_emergency"))

    def test_missing_team_contact_does_not_invent_a_recipient(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(get_demo_contact("fire_smoke"))


if __name__ == "__main__":
    unittest.main()
