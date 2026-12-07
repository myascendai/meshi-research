"""Matched prompt tests; fixtures remain inside owned tests; hosted only."""
import unittest
from unittest.mock import patch
from . import environment, prompts


class PromptTests(unittest.TestCase):
    def test_matching_and_recipe_diffs(self):
        context = {"task": "public-only", "asset": "a\r\n<&", "arbitrary key": [None, True, 1]}
        schema = {"finish": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}
        with patch.object(prompts, "initial_context", return_value=context), \
             patch.object(prompts, "public_rules", return_value="Public rules."), \
             patch.object(prompts, "tool_schemas", return_value=schema):
            self.assertEqual(prompts.messages_for({}, "jj"), prompts.messages_for({}, "sj"))
            for base in ("jj", "xj"):
                baseline = prompts.messages_for({}, base)[0]["content"]
                finish = prompts.messages_for({}, base + "_finish")[0]["content"]
                escaping = prompts.messages_for({}, base + "_escape")[0]["content"]
                vocab = prompts.messages_for({}, base + "_vocab")[0]["content"]
                self.assertEqual(finish.replace(prompts.FINISH_ONLY, "", 1), baseline)
                self.assertEqual(escaping.replace(prompts.ESCAPE_ONLY, "", 1), baseline)
                self.assertEqual(vocab.replace("tag_demo", "label_demo").replace("Cedar", "Moss"), baseline)
            for condition in ("jj", "xj", "jx", "xx", "sj"):
                text = prompts.messages_for({}, condition)[0]["content"]
                actual = environment.parse(text.split("\nPublic case:\n", 1)[1], prompts.environment_for(condition))
                self.assertEqual(actual, context)

    def test_feedback_full_treatment(self):
        results = [{"call_index": 0, "tool": "read", "result": {"status": "error", "error": "a\r\n<&"}}]
        for condition in prompts.CONDITIONS:
            arm = prompts.environment_for(condition)
            self.assertEqual(environment.parse(prompts.feedback(results, condition), arm), {"tool_results": results})
            payload = environment.parse(prompts.retry_feedback(condition), arm)
            self.assertEqual(payload["format_error"]["calls_executed"], 0)
            self.assertEqual(payload["format_error"]["retry_remaining"], 0)
            self.assertEqual(payload["format_error"]["message"], prompts.FORMAT_RETRY)
        with self.assertRaises(ValueError):
            prompts.arm_for("bad")


if __name__ == "__main__":
    unittest.main()
