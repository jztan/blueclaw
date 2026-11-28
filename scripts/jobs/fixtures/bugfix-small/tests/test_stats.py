import unittest

from textstats.stats import longest_word, median, word_count


class WordCount(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(word_count("one two three"), 3)

    def test_extra_whitespace(self):
        self.assertEqual(word_count("  one   two\nthree\t four "), 4)

    def test_empty(self):
        self.assertEqual(word_count(""), 0)


class Median(unittest.TestCase):
    def test_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_even(self):
        self.assertEqual(median([4, 1, 3, 2]), 2.5)


class Longest(unittest.TestCase):
    def test_tie_keeps_first(self):
        self.assertEqual(longest_word("aa bb c"), "aa")


if __name__ == "__main__":
    unittest.main()
