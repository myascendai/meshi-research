"""Public environment exactness; hosted only."""
import unittest
from . import environment
from .codec import FormatError


class EnvironmentTests(unittest.TestCase):
    def test_arbitrary_keys_and_types(self):
        value = {"": None, "1 bad:<&\r\n\t😀": {"entries": [True, 1, False, 0, None, "", [], {}]},
                 "text": 'CR\rLF\nCRLF\r\n\t"\\<&é é😀'}
        for arm in ("json", "xml"):
            text = environment.render(value, arm)
            actual = environment.parse(text, arm)
            self.assertEqual(actual, value)
            self.assertIs(type(actual["1 bad:<&\r\n\t😀"]["entries"][0]), bool)
            self.assertIs(type(actual["1 bad:<&\r\n\t😀"]["entries"][1]), int)
        self.assertIn("&#13;", environment.render(value, "xml"))

    def test_distinctions(self):
        for value in ({}, [], "", None, 0, False, "0", {"x": None}, {"x": ""}):
            for arm in ("json", "xml"):
                actual = environment.parse(environment.render(value, arm), arm)
                self.assertIs(type(actual), type(value))
                self.assertEqual(actual, value)

    def test_shared_integer_bound(self):
        for arm in ("json", "xml"):
            for value in (-9007199254740991, 9007199254740991, 0, True, False):
                actual = environment.parse(environment.render(value, arm), arm)
                self.assertEqual(actual, value)
                self.assertIs(type(actual), type(value))
            for value in (-9007199254740992, 9007199254740992):
                with self.assertRaises(FormatError):
                    environment.render(value, arm)
                text = str(value) if arm == "json" else "<integer>" + str(value) + "</integer>"
                with self.assertRaises(FormatError):
                    environment.parse(text, arm)

    def test_rejection(self):
        for value in (1.0, float("nan"), {1: "bad"}, "\ud800", "\x00"):
            for arm in ("json", "xml"):
                with self.assertRaises(FormatError):
                    environment.render(value, arm)
        for text in ('<object><entry><key>x</key><null/></entry><entry><key>x</key><null/></entry></object>',
                     '<object><entry><string>x</string><null/></entry></object>',
                     '<boolean>1</boolean>', '<integer>true</integer>', '<integer>01</integer>',
                     '<null> </null>', '<string><string>x</string></string>',
                     '<!DOCTYPE string SYSTEM "file:///etc/passwd"><string/>',
                     '<string xmlns="x">a</string>', '<string>a</string><!--extra-->'):
            with self.assertRaises(FormatError, msg=text):
                environment.parse(text, "xml")
        for text in ('{"x":1,"x":2}', '1.0', 'NaN', 'true false'):
            with self.assertRaises(FormatError):
                environment.parse(text, "json")


if __name__ == "__main__":
    unittest.main()
