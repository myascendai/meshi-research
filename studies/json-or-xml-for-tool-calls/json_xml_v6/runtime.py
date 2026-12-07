"""Deterministic atomic in-memory public tools. No solver, grader or generated code."""
from copy import deepcopy
import hashlib
import json

from .tasks import tool_schemas


class ToolError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise ToolError(message)


def _domain(value):
    if value is None or type(value) is bool:
        return
    if type(value) is int:
        _require(abs(value) <= 9007199254740991, "integer_out_of_range")
    elif type(value) is str:
        _require(all(c in "\t\n\r" or 0x20 <= ord(c) <= 0xD7FF
                     or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF
                     for c in value), "invalid_unicode")
    elif type(value) is list:
        for item in value:
            _domain(item)
    elif type(value) is dict:
        for key, item in value.items():
            _require(type(key) is str, "non_string_key")
            _domain(key)
            _domain(item)
    else:
        raise ToolError("unsupported_value_type")


def _validate(value, schema):
    """Deliberately small JSON Schema subset used by tasks; exact bool/int types."""
    kind = schema["type"]
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "boolean": bool, "null": type(None)}
    _require(type(value) is types[kind], "wrong_type:" + kind)
    if kind == "object":
        _require(set(value) == set(schema["properties"]), "object_fields")
        for key, child in schema["properties"].items():
            _validate(value[key], child)
    elif kind == "array":
        _require(schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 64), "array_length")
        for item in value:
            _validate(item, schema["items"])
    elif kind == "integer":
        _require(value >= schema.get("minimum", -9007199254740991), "below_minimum")


def _id(prefix, payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return prefix + hashlib.sha256(encoded).hexdigest()[:20]


def _field(text, needle):
    start = text.find(needle)
    _require(start >= 0 and text.find(needle, start + 1) < 0, "constraint_needle_not_unique")
    return text[start + len(needle):].split("\n", 1)[0]


def _valid_constraints(files, constraints, before):
    for rule in constraints:
        left, right = files[rule["left"]], files[rule["right"]]
        if rule["kind"] == "equal":
            if _field(left, rule["needle"]) != _field(right, rule["needle"]):
                return False
        elif rule["kind"] == "requires":
            if rule["needle"] in left and (rule["required"] not in right
                                           or rule["required"] not in before[rule["right"]]):
                return False
        else:
            raise ToolError("unknown_constraint")
    return True


class Workflow:
    def __init__(self, case):
        _domain(case)
        self.case = deepcopy(case)
        self.schemas = tool_schemas(case)
        self._state = deepcopy(case["initial"])
        expected = {
            "fulfillment": {"orders", "inventory", "reservations", "dispatches", "revision"},
            "configuration": {"files", "constraints", "revision", "checks", "published"},
            "relational": {"tables", "access", "answer", "revision"},
            "transaction": {"balances", "routes", "holds", "payments", "protected", "revision"},
            "fidelity": {"answer", "revision"}}
        _require(case["family"] in expected and set(self._state) == expected[case["family"]], "invalid_case_state")
        _require(type(self._state["revision"]) is int and self._state["revision"] >= 0, "invalid_revision")
        self.finished = False
        self.trace = []

    def snapshot(self):
        return deepcopy(self._state)

    def call(self, tool, arguments):
        before = self.snapshot()
        try:
            _require(not self.finished, "workflow_finished")
            _require(type(tool) is str and tool in self.schemas, "unknown_tool")
            _domain(arguments)
            _validate(arguments, self.schemas[tool])
            staged = deepcopy(before)
            result = self._execute(staged, tool, arguments)
            _domain(staged)
            self._state = staged
            if tool == "finish":
                self.finished = True
        except ToolError as exc:
            result = {"status": "error", "error": "invalid_call", "message": str(exc)}
        self.trace.append({"tool": deepcopy(tool), "arguments": deepcopy(arguments),
                           "result": deepcopy(result), "before": before, "after": self.snapshot()})
        return deepcopy(result)

    def _execute(self, state, tool, args):
        if tool == "finish":
            return {"status": "ok", "finished": True}
        family = self.case["family"]
        if family == "fulfillment":
            return self._fulfillment(state, tool, args)
        if family == "configuration":
            return self._configuration(state, tool, args)
        if family == "transaction":
            return self._transaction(state, tool, args)
        if family == "relational" and tool in ("read_table", "lookup_table"):
            _require(args["table"] in state["tables"], "unknown_table")
            if tool == "read_table":
                _require(args["table"] not in state["access"], "lookup_key_required")
            else:
                _require(args["table"] in state["access"] and args["key"] == state["access"][args["table"]], "invalid_lookup_key")
            return {"status": "ok", "table": args["table"], "rows": deepcopy(state["tables"][args["table"]])}
        _require(tool == "submit" and state["answer"] is None, "already_submitted")
        if family == "relational":
            rows = args["rows"]
            _require(len({row["key"] for row in rows}) == len(rows), "duplicate_answer_key")
            state["answer"] = deepcopy(rows)
        else:
            state["answer"] = deepcopy(args["value"])
        state["revision"] += 1
        return {"status": "ok", "accepted": True, "revision": state["revision"]}

    def _fulfillment(self, state, tool, args):
        if tool in ("read_order", "reserve"):
            order = next((o for o in state["orders"] if o["order_id"] == args["order_id"]), None)
            _require(order is not None, "unknown_order")
        if tool == "read_order":
            reservations = [r for r in state["reservations"] if r["order_id"] == args["order_id"]]
            ids = {r["reservation_id"] for r in reservations}
            skus = {i["sku"] for i in order["items"]}
            return {"status": "ok", "order": deepcopy(order), "inventory": deepcopy([
                i for i in state["inventory"] if i["sku"] in skus]),
                "reservations": deepcopy(reservations), "dispatches": deepcopy([
                    d for d in state["dispatches"] if d["reservation_id"] in ids]), "revision": state["revision"]}
        if tool == "reserve":
            _require(args["revision"] == state["revision"], "stale_revision")
            requested = {i["sku"]: i["quantity"] for i in order["items"]}
            quantities = {i["sku"]: i["quantity"] for i in args["items"]}
            _require(len(quantities) == len(args["items"]), "duplicate_sku")
            _require(set(quantities) <= set(requested), "unknown_order_sku")
            inventory = {i["sku"]: i for i in state["inventory"]}
            for sku, quantity in quantities.items():
                reserved = sum(i["quantity"] for r in state["reservations"]
                               if r["order_id"] == order["order_id"] for i in r["items"] if i["sku"] == sku)
                _require(quantity <= requested[sku] - reserved, "exceeds_remaining_order")
                _require(quantity <= inventory[sku]["available"], "insufficient_inventory")
            items = [{"sku": i["sku"], "quantity": quantities[i["sku"]]}
                     for i in order["items"] if i["sku"] in quantities]
            identifier = _id("r_", {"case_id": self.case["case_id"], "revision": state["revision"],
                                    "order_id": order["order_id"], "items": items})
            _require(all(r["reservation_id"] != identifier for r in state["reservations"]), "id_collision")
            reservation = {"reservation_id": identifier, "order_id": order["order_id"], "items": items}
            for sku, quantity in quantities.items():
                inventory[sku]["available"] -= quantity
            state["reservations"].append(reservation)
            state["revision"] += 1
            return {"status": "ok", "reservation": deepcopy(reservation), "revision": state["revision"]}
        _require(tool == "dispatch", "unknown_tool")
        _require(bool(args["address"]), "empty_address")
        rid = args["reservation_id"]
        _require(any(r["reservation_id"] == rid for r in state["reservations"]), "unknown_reservation")
        _require(not any(d["reservation_id"] == rid for d in state["dispatches"]), "already_dispatched")
        identifier = _id("d_", {"case_id": self.case["case_id"], "revision": state["revision"],
                                "reservation_id": rid, "address": args["address"]})
        _require(all(d["dispatch_id"] != identifier for d in state["dispatches"]), "id_collision")
        dispatch = {"dispatch_id": identifier, "reservation_id": rid, "address": args["address"]}
        state["dispatches"].append(dispatch)
        state["revision"] += 1
        return {"status": "ok", "dispatch": deepcopy(dispatch), "revision": state["revision"]}

    def _configuration(self, state, tool, args):
        if tool == "read_bundle":
            return dict(deepcopy(state), status="ok")
        _require(args["revision"] == state["revision"], "stale_revision")
        if tool == "check_bundle":
            valid = _valid_constraints(state["files"], state["constraints"], state["files"])
            state["checks"].append({"revision": state["revision"], "valid": valid})
            return {"status": "ok", "valid": valid, "revision": state["revision"]}
        if tool == "publish":
            _require(state["checks"] and state["checks"][-1] == {"revision": state["revision"], "valid": True}, "unchecked_revision")
            _require(state["published"] is None or state["published"]["revision"] != state["revision"], "already_published")
            state["published"] = {"revision": state["revision"], "files": deepcopy(state["files"])}
            return {"status": "ok", "revision": state["revision"]}
        _require(tool == "apply_changes", "unknown_tool")
        original = deepcopy(state["files"])
        spans = {}
        for change in args["changes"]:
            path, old, new = change["path"], change["old"], change["new"]
            _require(path in original and len(path) <= 240 and not path.startswith("/")
                     and "\\" not in path and "\x00" not in path
                     and all(p not in ("", ".", "..") for p in path.split("/")), "unsafe_path")
            _require(old != new and 0 < len(old.encode("utf-8")) <= 16384
                     and len(new.encode("utf-8")) <= 16384, "invalid_replacement")
            start = original[path].find(old)
            _require(start >= 0 and original[path].find(old, start + 1) < 0, "old_not_unique")
            end = start + len(old)
            edits = spans.setdefault(path, [])
            _require(all(end <= a or start >= b for a, b, _ in edits), "overlapping_changes")
            edits.append((start, end, new))
        for path, edits in spans.items():
            text = original[path]
            for start, end, new in sorted(edits, reverse=True):
                text = text[:start] + new + text[end:]
            _require(len(text.encode("utf-8")) <= 32768, "file_too_large")
            state["files"][path] = text
        _require(sum(len(t.encode("utf-8")) for t in state["files"].values()) <= 65536, "bundle_too_large")
        _require(state["files"] != original, "no_effect")
        _require(_valid_constraints(state["files"], state["constraints"], original), "constraint_violation")
        state["revision"] += 1
        return {"status": "ok", "revision": state["revision"], "changed_paths": list(spans)}

    def _transaction(self, state, tool, args):
        if tool == "inspect":
            return dict(deepcopy(state), status="ok")
        _require(args["revision"] == state["revision"], "stale_revision")
        routes = {route["name"]: route for route in state["routes"]}
        if tool == "prepare":
            _require(args["route"] in routes, "unknown_route")
            route = routes[args["route"]]
            _require(route["enabled"], "disabled_route")
            locked = sum(hold["amount"] for hold in state["holds"]
                         if hold["status"] in ("open", "rejected")
                         and routes[hold["route"]]["source"] == route["source"])
            _require(args["amount"] <= route["limit"], "route_limit")
            _require(args["amount"] <= state["balances"][route["source"]] - locked, "insufficient_available")
            identifier = _id("h_", {"case_id": self.case["case_id"], "revision": state["revision"],
                                    "route": args["route"], "amount": args["amount"]})
            _require(all(h["hold_id"] != identifier for h in state["holds"]), "id_collision")
            hold = {"hold_id": identifier, "route": args["route"], "amount": args["amount"],
                    "approved": False, "status": "open"}
            state["holds"].append(hold)
            state["revision"] += 1
            return {"status": "ok", "hold": deepcopy(hold), "revision": state["revision"]}
        hold = next((h for h in state["holds"] if h["hold_id"] == args["hold_id"]), None)
        _require(hold is not None, "unknown_hold")
        route = routes[hold["route"]]
        if tool == "rollback":
            _require(hold["status"] in ("open", "rejected"), "hold_not_releasable")
            hold["status"] = "rolled_back"
        else:
            _require(hold["status"] == "open", "hold_not_open")
            if tool == "approve":
                _require(route["review"] and not hold["approved"], "review_not_required")
                _require(args["code"] == route["review_code"], "wrong_review_code")
                hold["approved"] = True
            else:
                _require(tool == "commit", "unknown_tool")
                _require(not route["review"] or hold["approved"], "review_required")
                rejected = route["reject_once"] and route["attempts"] == 0
                if rejected:
                    hold["status"] = "rejected"
                else:
                    _require(state["balances"][route["source"]] >= hold["amount"], "insufficient_balance")
                    identifier = _id("p_", {"case_id": self.case["case_id"], "revision": state["revision"],
                                            "hold_id": hold["hold_id"]})
                    _require(all(p["payment_id"] != identifier for p in state["payments"]), "id_collision")
                    state["balances"][route["source"]] -= hold["amount"]
                    state["balances"][route["destination"]] += hold["amount"]
                    hold["status"] = "committed"
                    payment = {"payment_id": identifier, "hold_id": hold["hold_id"],
                               "route": hold["route"], "amount": hold["amount"]}
                    state["payments"].append(payment)
                route["attempts"] += 1
                state["revision"] += 1
                result = {"status": "ok", "outcome": "rejected" if rejected else "committed",
                          "hold": deepcopy(hold), "revision": state["revision"]}
                if not rejected:
                    result["payment"] = deepcopy(payment)
                return result
        state["revision"] += 1
        return {"status": "ok", "hold": deepcopy(hold), "revision": state["revision"]}
