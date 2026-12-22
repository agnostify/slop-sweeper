import unittest
from sizes import total

class TestTotal(unittest.TestCase):
    def test_newest(self):
        self.assertEqual(total([("a", 2), ("a", 3), ("b", 4)]), 7)

    def test_empty(self):
        self.assertEqual(total([]), 0)
