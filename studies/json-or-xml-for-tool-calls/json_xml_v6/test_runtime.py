"""HOSTED ONLY: atomicity/type checks plus literal scripted examples, not gold.

No general solver. Independent gold/judge must not derive answers from this file.
"""
from copy import deepcopy
import unittest

from .runtime import Workflow
from .tasks import inventory, initial_context


def case_named(name, split="heldout", variant="ordinary"):
    return next(c for c in inventory(split) if c["template_id"].endswith("-" + name)
                and c["variant"] == variant)


class RuntimeTests(unittest.TestCase):
    def ok(self, workflow, tool, arguments):
        result = workflow.call(tool, arguments)
        self.assertEqual(result["status"], "ok", result)
        return result

    def error_unchanged(self, workflow, tool, arguments):
        before = workflow.snapshot()
        result = workflow.call(tool, arguments)
        self.assertEqual(result["status"], "error", result)
        self.assertEqual(workflow.snapshot(), before)
        self.assertEqual(workflow.trace[-1]["before"], workflow.trace[-1]["after"])
        return result

    def test_reserve_atomic_strict_types_and_copies(self):
        case = case_named("all-lines")
        w = Workflow(case)
        target = case["metadata"]["public"]["target_order"]
        self.error_unchanged(w, "reserve", {"order_id": target, "revision": 0,
            "items": [{"sku": "tea", "quantity": 1}, {"sku": "cup", "quantity": 999}]})
        for bad in (True, 1.0, "1", None):
            self.error_unchanged(w, "reserve", {"order_id": target, "revision": 0,
                "items": [{"sku": "tea", "quantity": bad}]})
        self.error_unchanged(w, "reserve", {"order_id": target, "revision": False,
            "items": [{"sku": "tea", "quantity": 1}]})
        result = self.ok(w, "reserve", {"order_id": target, "revision": 0,
            "items": [{"sku": "cup", "quantity": 3}, {"sku": "tea", "quantity": 2}]})
        self.assertEqual(result["reservation"]["items"], [{"sku": "tea", "quantity": 2}, {"sku": "cup", "quantity": 3}])
        rid = result["reservation"]["reservation_id"]
        result["reservation"]["items"].clear()
        self.assertEqual(len(w.snapshot()["reservations"][-1]["items"]), 2)
        self.ok(w, "dispatch", {"reservation_id": rid, "address": "Dock 2"})
        self.assertEqual(w.snapshot()["revision"], 2)
        self.error_unchanged(w, "dispatch", {"reservation_id": rid, "address": "Dock 2"})
        self.ok(w, "finish", {"summary": "done"})
        self.assertTrue(w.finished)
        self.error_unchanged(w, "read_order", {"order_id": target})
        self.assertEqual(case["initial"]["revision"], 0)
        snapshot = w.snapshot()
        snapshot.clear()
        self.assertIn("orders", w.snapshot())

    def test_read_noop_and_remaining_seed(self):
        w = Workflow(case_named("already-shipped"))
        original = w.snapshot()
        target = w.case["metadata"]["public"]["target_order"]
        self.ok(w, "read_order", {"order_id": target})
        self.ok(w, "finish", {"summary": "already done"})
        self.assertEqual(w.snapshot(), original)
        w = Workflow(case_named("remaining-after-seed"))
        target = w.case["metadata"]["public"]["target_order"]
        self.error_unchanged(w, "reserve", {"order_id": target, "revision": 0,
            "items": [{"sku": "pad", "quantity": 4}]})
        self.ok(w, "reserve", {"order_id": target, "revision": 0,
            "items": [{"sku": "pad", "quantity": 3}, {"sku": "pen", "quantity": 3}]})

    def test_configuration_atomic_equal_constraint(self):
        w = Workflow(case_named("paired-atomic"))
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "a", "old": "version=1", "new": "version=2"}]})
        self.ok(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "a", "old": "version=1", "new": "version=2"},
            {"path": "b", "old": "version=1", "new": "version=2"}]})
        self.assertEqual(w.snapshot()["revision"], 1)

    def test_prerequisite_requires_prior_call(self):
        w = Workflow(case_named("prerequisite-enable"))
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "tls", "old": "ready=no", "new": "ready=yes"},
            {"path": "service", "old": "enabled=no", "new": "enabled=yes"}]})
        self.ok(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "tls", "old": "ready=no", "new": "ready=yes"}]})
        self.ok(w, "apply_changes", {"revision": 1, "changes": [
            {"path": "service", "old": "enabled=no", "new": "enabled=yes"}]})

    def test_configuration_checks_publication_staleness(self):
        w = Workflow(case_named("reject-repair-publish"))
        invalid = self.ok(w, "check_bundle", {"revision": 0})
        self.assertIs(invalid["valid"], False)
        self.assertEqual(w.snapshot()["revision"], 0)
        self.error_unchanged(w, "publish", {"revision": 0})
        self.ok(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "a", "old": "version=1", "new": "version=2"}]})
        self.error_unchanged(w, "publish", {"revision": 1})
        self.ok(w, "check_bundle", {"revision": 1})
        self.ok(w, "publish", {"revision": 1})
        self.assertEqual(w.snapshot()["published"]["files"], w.snapshot()["files"])
        self.error_unchanged(w, "publish", {"revision": 1})

    def test_configuration_overlap_unsafe_paths_whole_batch_rollback(self):
        case = case_named("scoped-edit")
        w = Workflow(case)
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "app.ini", "old": "[live]\nurl=old", "new": "[live]\nurl=new"},
            {"path": "note", "old": "missing", "new": "new"}]})
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "app.ini", "old": "url=old", "new": "url=new"}]})
        for path in ("../app.ini", "/app.ini", "app\\ini"):
            self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
                {"path": path, "old": "url=old", "new": "url=new"}]})
        case["initial"]["files"]["note"] = "aaa"
        w = Workflow(case)
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "note", "old": "aa", "new": "x"}]})
        self.error_unchanged(w, "apply_changes", {"revision": 0, "changes": [
            {"path": "note", "old": "aaa", "new": "x"},
            {"path": "note", "old": "aaa", "new": "y"}]})

    def test_relational_typed_null_missing_and_submit(self):
        w = Workflow(case_named("null-versus-missing"))
        read = self.ok(w, "read_table", {"table": "items"})
        self.assertIsNone(read["rows"][0]["rating"])
        self.assertNotIn("rating", read["rows"][1])
        self.assertIs(type(read["rows"][2]["rating"]), int)
        self.assertIs(type(read["rows"][3]["rating"]), bool)
        self.error_unchanged(w, "submit", {"rows": [{"key": "i1", "value": True}]})
        self.error_unchanged(w, "submit", {"rows": [{"key": "i1", "value": 1}, {"key": "i1", "value": 1}]})
        self.ok(w, "submit", {"rows": [{"key": "i1", "value": 1}]})
        self.error_unchanged(w, "submit", {"rows": []})
        self.ok(w, "finish", {"summary": "done"})
        self.assertEqual(w.snapshot()["revision"], 1)
        self.assertEqual(len(w.trace), 6)

    def test_dependent_lookup_keys_not_public_and_no_bypass(self):
        w = Workflow(case_named("two-hop"))
        context = initial_context(w.case)
        self.assertEqual(context["assets"]["tables"], ["people"])
        self.assertNotIn("k-T7b9", str(context))
        self.error_unchanged(w, "read_table", {"table": "teams"})
        self.error_unchanged(w, "lookup_table", {"table": "teams", "key": "wrong"})
        people = self.ok(w, "read_table", {"table": "people"})
        teams = self.ok(w, "lookup_table", people["rows"][0]["lookup"])
        self.error_unchanged(w, "read_table", {"table": "sites"})
        sites = self.ok(w, "lookup_table", teams["rows"][0]["lookup"])
        self.assertEqual(sites["rows"][0]["capacity"], 7)
        self.assertEqual(w.snapshot(), w.case["initial"])
        w = Workflow(case_named("evidence-argmin"))
        claims = self.ok(w, "read_table", {"table": "claims"})
        self.error_unchanged(w, "read_table", {"table": "sources"})
        self.ok(w, "lookup_table", claims["rows"][0]["lookup"])

    def test_review_wrong_code_and_repeated_commit(self):
        w = Workflow(case_named("review-approval"))
        hold = self.ok(w, "prepare", {"route": "r", "amount": 4, "revision": 0})["hold"]["hold_id"]
        self.error_unchanged(w, "commit", {"hold_id": hold, "revision": 1})
        self.error_unchanged(w, "approve", {"hold_id": hold, "code": "wrong", "revision": 1})
        self.ok(w, "approve", {"hold_id": hold, "code": "review-r", "revision": 1})
        self.ok(w, "commit", {"hold_id": hold, "revision": 2})
        self.assertEqual(w.snapshot()["balances"], {"A": 5, "B": 4})
        self.error_unchanged(w, "commit", {"hold_id": hold, "revision": 3})
        self.error_unchanged(w, "rollback", {"hold_id": hold, "revision": 3})

    def test_business_rejection_rollback_new_hold_retry_witness(self):
        w = Workflow(case_named("reject-retry-same"))
        self.ok(w, "inspect", {})
        first = self.ok(w, "prepare", {"route": "r", "amount": 6, "revision": 0})["hold"]["hold_id"]
        reject = self.ok(w, "commit", {"hold_id": first, "revision": 1})
        self.assertEqual(reject["outcome"], "rejected")
        self.assertEqual(w.snapshot()["balances"], {"A": 10, "B": 0})
        self.error_unchanged(w, "prepare", {"route": "r", "amount": 6, "revision": 2})
        self.ok(w, "rollback", {"hold_id": first, "revision": 2})
        second = self.ok(w, "prepare", {"route": "r", "amount": 6, "revision": 3})["hold"]["hold_id"]
        self.assertNotEqual(first, second)
        self.ok(w, "commit", {"hold_id": second, "revision": 4})
        self.ok(w, "finish", {"summary": "done"})
        state = w.snapshot()
        self.assertEqual(state["balances"], {"A": 4, "B": 6})
        self.assertEqual([h["status"] for h in state["holds"]], ["rolled_back", "committed"])
        self.assertEqual(state["routes"][0]["attempts"], 2)
        self.assertEqual(state["revision"], 5)

    def test_dependent_chain_witness(self):
        w = Workflow(case_named("dependent-two-leg"))
        self.error_unchanged(w, "prepare", {"route": "bc", "amount": 5, "revision": 0})
        first = self.ok(w, "prepare", {"route": "ab", "amount": 5, "revision": 0})["hold"]["hold_id"]
        self.ok(w, "commit", {"hold_id": first, "revision": 1})
        second = self.ok(w, "prepare", {"route": "bc", "amount": 5, "revision": 2})["hold"]["hold_id"]
        self.ok(w, "commit", {"hold_id": second, "revision": 3})
        self.ok(w, "finish", {"summary": "done"})
        self.assertEqual(w.snapshot()["balances"], {"A": 3, "B": 0, "C": 5})

    def test_fidelity_copy_finish_and_type_mutants(self):
        for case in inventory("fidelity"):
            w = Workflow(case)
            literal = initial_context(case)["assets"]["literal"]
            self.ok(w, "submit", {"value": deepcopy(literal)})
            self.ok(w, "finish", {"summary": "copied"})
            self.assertEqual(w.snapshot()["answer"], literal)
            self.assertTrue(w.finished)
            self.assertEqual(len(w.trace), 2)
        case = next(c for c in inventory("fidelity") if c["case_id"] == "fidelity-integer-bool")
        for key, bad in (("integer", True), ("integer", 1.0), ("boolean", 1)):
            w = Workflow(case)
            literal = deepcopy(case["metadata"]["literal"])
            literal[key] = bad
            self.error_unchanged(w, "submit", {"value": literal})

    def test_repeat_isolation_trace_copies_unknown_tools(self):
        case = case_named("direct-transfer")
        a, b = Workflow(case), Workflow(case)
        self.ok(a, "prepare", {"route": "r", "amount": 5, "revision": 0})
        self.assertEqual(b.snapshot(), case["initial"])
        self.error_unchanged(a, "prepare", {"route": "r", "amount": 1, "revision": 0})
        self.error_unchanged(a, "inspect", {"extra": 1})
        self.error_unchanged(a, "unknown", {})
        self.error_unchanged(a, [], {})
        self.assertEqual(set(a.trace[0]), {"tool", "arguments", "result", "before", "after"})
        self.assertEqual(a.trace[0]["before"], case["initial"])
        self.assertEqual(a.trace[0]["after"]["revision"], 1)


if __name__ == "__main__":
    unittest.main()
