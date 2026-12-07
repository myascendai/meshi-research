"""Orchestration checks, synthetic service only; execute on the designated execution host only."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from . import trial
from .codec import render

SCHEMAS = {name: {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
           for name in ("read", "fail", "finish")}
ITEM = {"trial_id": 1, "condition": "jj", "panel": "heldout"}
CASE = {"case_id": "synthetic-owned-test"}


class Service:
    def __init__(self, case):
        self.finished = False
        self.trace = []
        self.calls = 0

    def snapshot(self):
        return {"calls": self.calls}

    def call(self, tool, arguments):
        before = self.snapshot()
        self.calls += 1
        self.finished = tool == "finish"
        result = {"status": "error" if tool == "fail" else "ok"}
        self.trace.append({"tool": tool, "arguments": deepcopy(arguments), "result": result,
                           "before": before, "after": self.snapshot()})
        return result


def response(*tools):
    return render([{"tool": tool, "arguments": {}} for tool in tools], "json", SCHEMAS)


class TrialTests(unittest.TestCase):
    def run_synthetic(self, exchange, item=None, clock=None):
        events = []
        with patch.object(trial, "Workflow", Service), \
             patch.object(trial, "tool_schemas", return_value=SCHEMAS), \
             patch.object(trial, "messages_for", return_value=[{"role": "user", "content": "synthetic"}]), \
             patch.object(trial, "monotonic", clock or (lambda: 0)):
            result = trial.run_trial(item or ITEM, CASE, exchange, events.append)
        return result, events

    def test_eight_including_retry(self):
        turns = []
        def exchange(item, messages, turn):
            turns.append(turn)
            return "invalid" if turn == 1 else response("read")
        result, events = self.run_synthetic(exchange)
        self.assertEqual(turns, list(range(1, 9)))
        self.assertEqual(result["counts"]["generations"], 8)
        self.assertEqual(result["counts"]["format_failures"], 1)
        self.assertEqual(result["counts"]["tool_calls"], 7)
        self.assertEqual(sum(e.get("feedback_kind") == "format_retry" for e in events), 1)
        result, _ = self.run_synthetic(lambda *args: "invalid")
        self.assertEqual(result["counts"]["generations"], 2)
        self.assertEqual(result["stop_reason"], "format_retry_limit")

    def test_total_call_cap(self):
        result, events = self.run_synthetic(lambda *args: response(*(["read"] * 40)))
        self.assertEqual(result["counts"]["tool_calls"], 64)
        self.assertEqual(result["counts"]["generations"], 2)
        self.assertEqual(result["stop_reason"], "tool_call_limit")
        self.assertEqual(len([e for e in events if e["type"] == "tool_result"]), 64)

    def test_fidelity_single_turn(self):
        for value in ("invalid", response("read")):
            result, events = self.run_synthetic(lambda *args: value, {**ITEM, "panel": "fidelity"})
            self.assertEqual(result["counts"]["generations"], 1)
            self.assertFalse(any(e["type"] == "feedback" for e in events))
            self.assertEqual(result["stop_reason"], "fidelity_single_turn")
        result, _ = self.run_synthetic(lambda *args: response("read", "finish"), {**ITEM, "panel": "fidelity"})
        self.assertEqual(result["stop_reason"], "finished")

    def test_errors_stop_batch_not_trial(self):
        result, _ = self.run_synthetic(lambda item, messages, turn:
                                     response("fail", "read") if turn == 1 else response("finish"))
        self.assertEqual([entry["tool"] for entry in result["trace"]], ["fail", "finish"])
        self.assertEqual(result["counts"]["tool_failures"], 1)
        self.assertTrue(result["finished"])

    def test_unknown_and_structured_sources(self):
        result, events = self.run_synthetic(lambda *args: {"unknown": True, "error": "timeout"})
        self.assertTrue(result["unknown"])
        self.assertFalse(result["evaluable"])
        self.assertEqual(events[1]["source_kind"], "unknown")
        result, events = self.run_synthetic(lambda *args: {"structured": {"calls": [{"tool": "finish", "arguments": {}}]}})
        self.assertTrue(result["finished"])
        self.assertEqual(events[1]["source_kind"], "structured_service_object")

    def test_deadline_after_exchange(self):
        now = [0]
        def exchange(*args):
            now[0] = 1500
            return response("finish")
        result, events = self.run_synthetic(exchange, clock=lambda: now[0])
        self.assertEqual(result["stop_reason"], "trial_deadline")
        self.assertEqual(result["counts"]["generations"], 1)
        self.assertEqual(result["counts"]["tool_calls"], 0)
        self.assertEqual(result["elapsed_seconds"], 1500)
        self.assertEqual(events[1]["type"], "generation")

    def test_zero_inference_deadline(self):
        now = iter([0, 1500, 1500, 1500])
        def forbidden(*args):
            self.fail("deadline must prevent dispatch")
        result, _ = self.run_synthetic(forbidden, clock=lambda: next(now))
        self.assertEqual(result["counts"]["generations"], 0)
        self.assertEqual(result["stop_reason"], "trial_deadline")

    def test_deadline_admission_margin(self):
        for at, admitted in ((1290, True), (1290.001, False), (1499, False)):
            ticks = [0]
            def clock():
                ticks[0] += 1
                return 0 if ticks[0] == 1 else at
            dispatched = []
            def exchange(*args):
                dispatched.append(True)
                return response("finish")
            result, events = self.run_synthetic(exchange, clock=clock)
            self.assertEqual(bool(dispatched), admitted)
            self.assertEqual(result["stop_reason"], "finished" if admitted else "trial_deadline")
            self.assertEqual(result["counts"]["generations"], int(admitted))
            self.assertEqual(events[0]["limits"]["deadline_admission_margin_seconds"], 210)
            self.assertEqual(events[0]["limits"]["deadline_policy"], "admission_cutoff_not_strict_kill")

    def test_nondispatch_boundary(self):
        class Hold(Exception):
            dispatch_not_attempted = True
        events = []
        def exchange(*args):
            raise Hold("synthetic admission hold")
        with patch.object(trial, "Workflow", Service), \
             patch.object(trial, "tool_schemas", return_value=SCHEMAS), \
             patch.object(trial, "messages_for", return_value=[]), \
             patch.object(trial, "monotonic", return_value=0):
            with self.assertRaises(Hold):
                trial.run_trial(ITEM, CASE, exchange, events.append)
        boundary = events[-1]
        self.assertEqual(boundary["type"], "trial_boundary")
        self.assertEqual(boundary["counts"]["generations"], 0)
        self.assertEqual(boundary["finalstate"], {"calls": 0})
        self.assertFalse(any(e["type"] == "generation" for e in events))
        self.assertFalse(any(e["type"] == "trial_result" for e in events))

    def test_complete_prompt_resource_boundary(self):
        class InputLimitExceeded(Exception):
            dispatch_not_attempted = True
            resource_limit = "complete_prompt_schema_bytes"
        events = []
        messages = [{"role": "user", "content": "preserved exact prompt\r\n"}]
        def exchange(*args):
            raise InputLimitExceeded()
        with patch.object(trial, "Workflow", Service), \
             patch.object(trial, "tool_schemas", return_value=SCHEMAS), \
             patch.object(trial, "messages_for", return_value=messages), \
             patch.object(trial, "monotonic", return_value=0):
            with self.assertRaises(InputLimitExceeded):
                trial.run_trial(ITEM, CASE, exchange, events.append)
        boundary = events[-1]
        self.assertEqual(boundary["stop_reason"], "resource_limit")
        self.assertEqual(boundary["resource_limit"], "complete_prompt_schema_bytes")
        self.assertFalse(boundary["unknown"])
        self.assertFalse(boundary["evaluable"])
        self.assertEqual(boundary["counts"]["generations"], 0)
        self.assertEqual(boundary["messages"], messages)
        self.assertFalse(any(e["type"] == "generation" for e in events))

    def test_deadline_during_call_retains_state(self):
        now = [0]
        class SlowService(Service):
            def call(self, tool, arguments):
                result = super().call(tool, arguments)
                now[0] = 1500
                return result
        with patch.object(trial, "Workflow", SlowService), \
             patch.object(trial, "tool_schemas", return_value=SCHEMAS), \
             patch.object(trial, "messages_for", return_value=[]), \
             patch.object(trial, "monotonic", side_effect=lambda: now[0]):
            result = trial.run_trial(ITEM, CASE, lambda *args: response("read", "finish"), lambda event: None)
        self.assertEqual(result["counts"]["tool_calls"], 1)
        self.assertEqual(result["finalstate"], {"calls": 1})
        self.assertEqual(result["stop_reason"], "trial_deadline")

    def test_hold_retains_previous_turn(self):
        class Hold(Exception):
            dispatch_not_attempted = True
        events = []
        def exchange(item, messages, turn):
            if turn == 2:
                raise Hold()
            return response("read")
        with patch.object(trial, "Workflow", Service), \
             patch.object(trial, "tool_schemas", return_value=SCHEMAS), \
             patch.object(trial, "messages_for", return_value=[]), \
             patch.object(trial, "monotonic", return_value=0):
            with self.assertRaises(Hold):
                trial.run_trial(ITEM, CASE, exchange, events.append)
        self.assertEqual(events[-1]["finalstate"], {"calls": 1})
        self.assertEqual(events[-1]["counts"]["generations"], 1)
        self.assertEqual(events[-1]["attempted_turn"], 2)

    def test_prompt_lower_bound(self):
        with patch.object(trial, "MAX_PROMPT_BYTES", 1):
            result, events = self.run_synthetic(lambda *args: self.fail("oversize dispatch"))
        self.assertEqual(result["stop_reason"], "prompt_byte_limit")
        self.assertEqual(result["counts"]["generations"], 0)


if __name__ == "__main__":
    unittest.main()
