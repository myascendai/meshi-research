"""Deterministic checks; execute on the designated execution host only."""
import unittest
from . import codec


def schemas():
    return {"copy": {"type": "object", "properties": {
        "text": {"type": "string"}, "count": {"type": "integer"},
        "flag": {"type": "boolean"}, "nothing": {"type": "null"},
        "values": {"type": "array", "items": {"type": "string"}}},
        "required": ["text", "count", "flag", "nothing", "values"], "additionalProperties": False},
        "finish": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}


class CodecTests(unittest.TestCase):
    def test_roundtrip(self):
        calls = [{"tool": "copy", "arguments": {"text": 'a\r\nb\rc\n\t<&"\\é é😀',
                  "count": -12, "flag": True, "nothing": None, "values": ["", "a\r\n"]}},
                 {"tool": "finish", "arguments": {}}]
        for arm in ("json", "xml"):
            text = codec.render(calls, arm, schemas())
            self.assertEqual(codec.parse(text, arm, schemas()), calls)
        self.assertIn("&#13;", codec.render(calls, "xml", schemas()))

    def test_strict_types(self):
        base = {"text": "", "count": 0, "flag": False, "nothing": None, "values": []}
        for key, bad in (("count", True), ("flag", 1), ("count", 1.0), ("text", "\x00")):
            with self.assertRaises(codec.FormatError):
                codec.validate_arguments("copy", {**base, key: bad}, schemas())
        with self.assertRaises(codec.FormatError):
            codec.validate_arguments("copy", {**base, "extra": ""}, schemas())
        with self.assertRaises(codec.FormatError):
            codec.parse('{"calls":[],"calls":[]}', "json", schemas())
        for token in ("1.0", "1e0", "NaN", "-0"):
            with self.assertRaises(codec.FormatError):
                codec.parse('{"calls":[{"tool":"copy","arguments":{"count":' + token + '}}]}', "json", schemas())

    def test_xml_rejection(self):
        for text in ('<!DOCTYPE calls [<!ENTITY x "x">]><calls/>',
                     '<!--x--><calls/>', '<?x y?><calls/>', '<calls xmlns="x"/>',
                     '<calls>bad</calls>', '<calls><call><tool>finish</tool><tool>finish</tool><arguments/></call></calls>',
                     '<calls><call><tool>finish</tool><arguments extra="1"/></call></calls>',
                     '<calls>&#0;</calls>', '<calls><call></calls>'):
            with self.assertRaises(codec.FormatError, msg=text):
                codec.parse(text, "xml", schemas())

    def test_finish_last_and_projection(self):
        with self.assertRaises(codec.FormatError):
            codec.render([{"tool": "finish", "arguments": {}}, {"tool": "finish", "arguments": {}}], "json", schemas())
        projection = codec.structured_schema(schemas())
        self.assertFalse(projection["additionalProperties"])
        self.assertEqual(len(projection["properties"]["calls"]["items"]["anyOf"]), 2)
        bad = {"bad": {"type": "object", "properties": {"x": {"type": "string"}}, "required": []}}
        with self.assertRaises(ValueError):
            codec.structured_schema(bad)

    def test_bounds(self):
        with self.assertRaises(codec.FormatError):
            codec.parse(" " * (codec.MAX_BYTES + 1), "xml", schemas())
        with self.assertRaises(codec.FormatError):
            codec.parse("<calls>" + "<x>" * 65 + "</x>" * 65 + "</calls>", "xml", schemas())


if __name__ == "__main__":
    unittest.main()
