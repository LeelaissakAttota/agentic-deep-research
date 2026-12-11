"""CER / WER math tests (no OCR engine required)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from scripts.bench_ocr_accuracy import (
    _normalize_ws,
    _levenshtein,
    cer,
    wer,
)


class TestNormalizeWS:
    def test_collapse_whitespace(self):
        assert _normalize_ws("hello   world") == "hello world"
        assert _normalize_ws("  hello  world  ") == "hello world"
        assert _normalize_ws("\thello\nworld\t") == "hello world"
        assert _normalize_ws("") == ""

    def test_preserve_single_spaces(self):
        assert _normalize_ws("a b c") == "a b c"


class TestLevenshtein:
    def test_same_strings(self):
        assert _levenshtein("hello", "hello") == 0
        assert _levenshtein("a", "a") == 0

    def test_insertion(self):
        assert _levenshtein("", "a") == 1
        assert _levenshtein("a", "ab") == 1

    def test_deletion(self):
        assert _levenshtein("ab", "a") == 1

    def test_substitution(self):
        assert _levenshtein("a", "b") == 1
        assert _levenshtein("ab", "ac") == 1


class TestCER:
    def test_exact_match(self):
        assert cer("hello world", "hello world") == 0.0

    def test_all_wrong(self):
        assert cer("abc", "xyz") == 1.0

    def test_single_char_diff(self):
        assert cer("hello", "hallo") == 1 / 5  # 1 edit / 5 chars

    def test_empty_expected(self):
        assert cer("", "") == 0.0
        assert cer("a", "") == 1.0  # inf handled as 1.0


class TestWER:
    def test_exact_match(self):
        assert wer("hello world", "hello world") == 0.0

    def test_all_wrong(self):
        assert wer("foo bar", "baz qux") == 1.0

    def test_one_word_diff(self):
        assert wer("hello world", "hello there") == 1 / 2

    def test_extra_word(self):
        assert wer("hello world extra", "hello world") == 1 / 2  # 1 edit / 2 ref words

    def test_missing_word(self):
        assert wer("hello", "hello world") == 1 / 2

    def test_case_insensitive(self):
        # wer is case-sensitive: "Hello" != "hello"
        assert wer("Hello World", "hello world") > 0.0
        assert wer("hello world", "hello world") == 0.0

    def test_punctuation_normalized(self):
        # punctuation attached to words creates different tokens
        assert wer("hello, world!", "hello world") == 1.0

    def test_empty_expected(self):
        assert wer("", "") == 0.0
        assert wer("a", "") == 1.0  # inf handled as 1.0
