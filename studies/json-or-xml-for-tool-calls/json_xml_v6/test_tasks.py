"""HOSTED ONLY: corpus/API checks. Never run on the authoring machine."""
from copy import deepcopy
import unittest

from .tasks import FAMILIES, inventory, initial_context, public_rules, tool_schemas


def _typed(value):
    if isinstance(value, dict):
        return (dict, sorted((k, _typed(v)) for k, v in value.items()))
    if isinstance(value, list):
        return (list, [_typed(v) for v in value])
    return (type(value), value)


class TasksTests(unittest.TestCase):
    def test_dimensions_disjointness_coverage(self):
        counts = {"development": 4, "pilot": 8, "heldout": 96, "recipe": 8, "fidelity": 24}
        case_ids, template_ids = set(), set()
        for split, count in counts.items():
            cases = inventory(split)
            self.assertEqual(len(cases), count)
            self.assertEqual(len({c["case_id"] for c in cases}), count)
            self.assertFalse(case_ids & {c["case_id"] for c in cases})
            this_templates = {c["template_id"] for c in cases}
            self.assertFalse(template_ids & this_templates)
            case_ids.update(c["case_id"] for c in cases)
            template_ids.update(this_templates)
            if split != "fidelity":
                for family in FAMILIES:
                    selected = [c for c in cases if c["family"] == family]
                    self.assertEqual(len(selected), count // 4)
            else:
                self.assertEqual(len(this_templates), 24)
        heldout = inventory("heldout")
        self.assertEqual(len({c["template_id"] for c in heldout}), 48)
        for family in FAMILIES:
            cases = [c for c in heldout if c["family"] == family]
            self.assertEqual(len({c["metadata"]["graph_signature"] for c in cases}), 12)
            # Existence witness only; hosted owns seeded selection and frozen IDs.
            subset = cases[:16]
            self.assertEqual(len(subset), 16)
            self.assertEqual(len({c["template_id"] for c in subset}), 8)
            self.assertEqual({c["metadata"]["graph_class"] for c in subset},
                             {c["metadata"]["graph_class"] for c in cases})
            self.assertGreaterEqual(len({c["metadata"]["graph_class"] for c in subset}), 4)

    def test_independent_copies(self):
        for split in ("development", "pilot", "heldout", "recipe", "fidelity"):
            first = inventory(split)
            saved = deepcopy(first)
            first[0]["metadata"]["corruption"] = True
            first[0]["initial"].clear()
            self.assertEqual(_typed(inventory(split)), _typed(saved))
        with self.assertRaises(ValueError):
            inventory("unknown")

    def test_public_context_no_hidden_initial(self):
        for split in ("development", "pilot", "heldout", "recipe", "fidelity"):
            for case in inventory(split):
                context = initial_context(case)
                self.assertEqual(set(context), {"case_id", "family", "task", "metadata", "assets"})
                self.assertNotIn("initial", context)
                self.assertNotEqual(context["case_id"], case["case_id"])
                self.assertTrue(context["case_id"].startswith("case-"))
                self.assertEqual(len(context["case_id"]), 25)
                self.assertNotIn(case["template_id"], str(context))
                self.assertEqual(context["case_id"], initial_context(case)["case_id"])
                self.assertNotIn("pattern", context["metadata"])
                self.assertNotIn("graph_signature", context["metadata"])
                self.assertTrue(public_rules(case))
                if case["family"] == "fidelity":
                    self.assertEqual(_typed(context["assets"]["literal"]), _typed(case["metadata"]["literal"]))
                context["metadata"].clear()
                context["assets"].clear()
                self.assertTrue(initial_context(case)["assets"])

    def test_schema_closed_no_unions_or_answer_constants(self):
        def check(schema):
            self.assertNotIn("oneOf", schema)
            self.assertNotIn("anyOf", schema)
            self.assertNotIn("const", schema)
            self.assertNotIn("enum", schema)
            self.assertIs(type(schema["type"]), str)
            if schema["type"] == "object":
                self.assertEqual(set(schema["required"]), set(schema["properties"]))
                self.assertIs(schema["additionalProperties"], False)
                for child in schema["properties"].values():
                    check(child)
            elif schema["type"] == "array":
                check(schema["items"])
        for split in ("heldout", "fidelity"):
            for case in inventory(split):
                schemas = tool_schemas(case)
                for schema in schemas.values():
                    check(schema)
                schemas.clear()
                self.assertIn("finish", tool_schemas(case))

    def test_variant_graph_matching(self):
        cases = inventory("heldout")
        for first, second in zip(cases[::2], cases[1::2]):
            self.assertEqual(first["template_id"], second["template_id"])
            self.assertEqual(first["task"], second["task"])
            for key in ("pattern", "graph_signature", "graph_class", "coverage", "depth"):
                self.assertEqual(first["metadata"][key], second["metadata"][key])
            self.assertEqual(tool_schemas(first), tool_schemas(second))
            self.assertEqual((first["variant"], second["variant"]), ("ordinary", "stress"))
            self.assertNotEqual(first["initial"], second["initial"])

    def test_shared_domain(self):
        def check(value):
            self.assertIn(type(value), (dict, list, str, int, bool, type(None)))
            if type(value) is dict:
                for key, item in value.items():
                    self.assertIs(type(key), str)
                    check(key)
                    check(item)
            elif type(value) is list:
                for item in value:
                    check(item)
            elif type(value) is int:
                self.assertLessEqual(abs(value), 9007199254740991)
            elif type(value) is str:
                self.assertTrue(all(c in "\t\r\n" or 0x20 <= ord(c) <= 0xD7FF
                                    or 0xE000 <= ord(c) <= 0xFFFD
                                    or 0x10000 <= ord(c) <= 0x10FFFF for c in value))
        for split in ("development", "pilot", "heldout", "recipe", "fidelity"):
            for case in inventory(split):
                check(case)


if __name__ == "__main__":
    unittest.main()
