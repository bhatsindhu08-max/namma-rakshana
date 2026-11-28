"""Tests for the explicit mock image-analysis adapter."""

import unittest

from app.services.analysis import analyze_image


class MockAnalysisTests(unittest.TestCase):
    def test_mock_output_is_explicit_and_uncertain(self):
        result = analyze_image(b"test image bytes")

        self.assertEqual(result["mode"], "mock")
        self.assertEqual(result["category"], "uncertain")
        self.assertIsNone(result["confidence"])
        self.assertTrue(result["needs_human_review"])
        self.assertIn("no image analysis was performed", result["summary"])
        self.assertTrue(result["limitations"])


if __name__ == "__main__":
    unittest.main()