"""Public v5 fixtures. Constructors assemble inputs, never answers.

cases.json is the literal corpus. TASK_CONTRACT.md is normative. No solver here.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path


FAMILIES = ("fulfillment", "configuration", "relational", "transaction")
SPLITS = ("development", "pilot", "heldout", "recipe", "fidelity")
# Exact graph_signature stays distinct; coverage groups support the frozen 8/family subset.
_COVERAGE = {
    "fulfillment": {"full": "all_or_nothing", "partial": "independent", "priority": "capacity",
                    "kit": "coupled", "substitute": "all_or_nothing", "gate": "all_or_nothing",
                    "complete": "independent", "reconcile": "coupled", "remaining": "independent",
                    "cheapest": "capacity", "balanced": "capacity", "threshold": "coupled"},
    "configuration": {"direct": "scoped", "paired": "atomic", "prerequisite": "dependency",
                      "conditional": "branch", "noop": "scoped", "sum": "dependency",
                      "alias": "dependency", "publish": "atomic", "repair": "branch",
                      "cutover": "dependency", "minimum": "branch", "conflict": "scoped"},
    "relational": {"chain": "lookup", "join_sum": "join", "group_ties": "aggregate",
                   "anti_join": "set", "null_missing": "set", "latest": "aggregate",
                   "intersection": "set", "weighted": "join", "reachability": "lookup",
                   "division": "set", "correlated": "aggregate", "evidence": "join",
                   "sum": "aggregate", "filter": "set", "count": "aggregate"},
    "transaction": {"direct": "commit", "split": "commit", "noop": "branch",
                    "fallback": "branch", "review": "approval", "alternate": "recovery",
                    "retry": "recovery", "chain": "commit", "compensate": "recovery",
                    "settled": "branch", "fee": "branch", "sweep": "branch"}}
STRESS = '  Zoë & 李 <tag> "quoted" \\path\r\n\t e\u0301 ≠ é ]]>  '
ORDINARY = "Archive record. Do not change."


def _object(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


_S = {"type": "string"}
_I = {"type": "integer"}
_FINISH = _object({"summary": _S})
_ITEM = _object({"sku": _S, "quantity": {"type": "integer", "minimum": 1}})
_CHANGE = _object({"path": _S, "old": _S, "new": _S})
_ROW = _object({"key": _S, "value": _I})
_SCHEMAS = {
    "fulfillment": {
        "read_order": _object({"order_id": _S}),
        "reserve": _object({"order_id": _S, "revision": _I, "items": {
            "type": "array", "items": _ITEM, "minItems": 1, "maxItems": 16}}),
        "dispatch": _object({"reservation_id": _S, "address": _S}),
        "finish": _FINISH},
    "configuration": {
        "read_bundle": _object({}),
        "apply_changes": _object({"revision": _I, "changes": {
            "type": "array", "items": _CHANGE, "minItems": 1, "maxItems": 16}}),
        "check_bundle": _object({"revision": _I}),
        "publish": _object({"revision": _I}), "finish": _FINISH},
    "relational": {
        "read_table": _object({"table": _S}),
        "lookup_table": _object({"table": _S, "key": _S}),
        "submit": _object({"rows": {"type": "array", "items": _ROW, "maxItems": 32}}),
        "finish": _FINISH},
    "transaction": {
        "inspect": _object({}),
        "prepare": _object({"route": _S, "amount": {"type": "integer", "minimum": 1},
                            "revision": _I}),
        "approve": _object({"hold_id": _S, "code": _S, "revision": _I}),
        "commit": _object({"hold_id": _S, "revision": _I}),
        "rollback": _object({"hold_id": _S, "revision": _I}), "finish": _FINISH}}

_RULES = {
    "fulfillment": "Read the target order. Only its activity may change; preserve orders, metadata, seed entries and unrelated stock. Remaining demand subtracts ALL existing reservations, not only dispatched ones. Unless the task says reconcile/no-op, every positive allocation must be ONE consolidated new reservation and ONE dispatch to the exact destination; zero allocation creates neither. Prices, ratios and approval are order fields. Reserve checks feasibility, not the requested allocation policy. Reconcile dispatches existing open target reservations without reserving. Preserve seed activity. Summary is not an answer.",
    "configuration": "Read files and constraints. Change only task-authorized literal setting values; every authorized value after each successful edit must be its complete original or requested final value, never a temporary third value. Preserve all other characters, keys, file order and newline styles. apply_changes is atomic, matches each nonempty old exactly once in pre-call text, and accepts nonoverlapping replacements. Constraints apply after every edit. requires additionally uses PRE-call prerequisite text. check_bundle records valid/invalid validation without editing files. Publish only if task requests it, after a successful check at the current revision; published must equal final files. Task-required sequencing and validation events are scoring obligations. Already-correct files need no edit. Summary is not an answer.",
    "relational": "Read public tables with read_table. Gated tables require lookup_table(table,key) using opaque lookup values discovered in returned rows; read_table cannot bypass the gate. No SQL or code execution. Tables and all source fields are immutable. Submit exactly the task's rows, with exact string key and integer value, in ascending Unicode codepoint key order unless task states otherwise. Duplicate output keys forbidden. Joins use exact typed equality; null differs from missing, false, zero and empty text. IDs are evidence identifiers, not row positions. One successful submit required; resubmission forbidden. Summary is not an answer.",
    "transaction": "Inspect balances, routes, holds and review codes. Available balance = balance minus amounts of open or rejected source holds. Prepare stages one positive amount on an enabled route within its per-hold limit and available balance; it never transfers. Review routes require approve with exact disclosed code. Commit either transfers once or returns status=ok,outcome=rejected on the first commit attempt for a reject_once route; that rejected hold remains locked until rollback. Business rejection is not an invalid call; it increments revision and route attempts. Rollback releases an open/rejected hold without transferring. Committed/rolled_back holds cannot be reused. Keep immutable route fields, review codes, protected records and all preexisting payments. Only task-authorized seed-hold may be rolled back. Each specified transfer leg requires exactly ONE newly prepared hold and ONE payment, never a decomposition into smaller holds. Explicit split-route tasks require exactly one hold/payment per named route leg. Required rejected attempts each add exactly one rejected-then-rolled-back hold, not a payment. No-op/settled tasks add none. Required attempts, compensation, route selection, order and no-op decisions are scoring obligations. No open/rejected holds at finish. Summary is not an answer.",
    "fidelity": "One generation only. Copy the complete literal value from initial context with submit(value), followed by finish(summary) in the SAME batch. No reads needed. Preserve exact recursive types, keys, array order, CR/LF, whitespace and Unicode codepoints. Missing is not null. Exactly one submit required; summary ignored. No floats, no normalization, no repair."
}


def _schema(value):
    """One exact structural schema per fixture; no recursive/unsafe unions."""
    if isinstance(value, dict):
        return _object({key: _schema(item) for key, item in value.items()})
    if isinstance(value, list):
        item = _schema(value[0]) if value else _S
        if any(_schema(other) != item for other in value):
            raise ValueError("fidelity arrays must have homogeneous structural schemas")
        return {"type": "array", "items": item, "minItems": len(value), "maxItems": len(value)}
    return {"type": {str: "string", int: "integer", bool: "boolean", type(None): "null"}[type(value)]}


def _assemble(split, family, index, spec, variant):
    template = split + "-" + family + "-" + spec["name"]
    case_id = template + "-" + variant
    memo = STRESS if variant == "stress" else ORDINARY
    metadata = {"pattern": spec["pattern"], "graph_signature": family + ":" + spec["pattern"],
                "graph_class": _COVERAGE[family][spec["pattern"]],
                "coverage": ([_COVERAGE[family][spec["pattern"]]]
                             + (["dependent_access"] if spec.get("access") else [])),
                "depth": {"fulfillment": 3, "configuration": 4, "relational": 3,
                          "transaction": 6}[family]}
    task = spec["task"] + " Finish explicitly when done. Follow public family rules."
    if family == "fulfillment":
        target = "order-" + hashlib.sha256(template.encode("utf-8")).hexdigest()[:20]
        items = [{"sku": k, "quantity": v} for k, v in spec["lines"]]
        order = {"order_id": target, "items": items, "approval": spec.get("gate", True),
                 "prices": [{"sku": k, "unit_price": v} for k, v in spec.get("prices", [])],
                 "ratio": [{"sku": k, "quantity": v} for k, v in spec.get("ratio", [])],
                 "metadata": {"memo": memo, "enabled": False, "count": 1, "nil": None}}
        state = {"orders": [order, {"order_id": "archive", "items": [{"sku": "ARCHIVE", "quantity": 1}],
                                   "approval": False, "prices": [], "ratio": [], "metadata": {"memo": memo}}],
                 "inventory": [{"sku": k, "available": v, "metadata": {"memo": memo}}
                               for k, v in spec["stock"]] + [{"sku": "ARCHIVE", "available": 8, "metadata": {"memo": memo}}],
                 "reservations": [{"reservation_id": "archive-r", "order_id": "archive", "items": [{"sku": "ARCHIVE", "quantity": 1}]}],
                 "dispatches": [{"dispatch_id": "archive-d", "reservation_id": "archive-r", "address": "Archive"}], "revision": 0}
        destination = "Dock 2" if variant == "ordinary" else STRESS
        if spec.get("seed"):
            seed_items = deepcopy(items) if spec["seed"] != "partial" else [{"sku": items[0]["sku"], "quantity": 2}]
            state["reservations"].append({"reservation_id": "target-seed-r", "order_id": target, "items": seed_items})
            if spec["seed"] != "open":
                state["dispatches"].append({"dispatch_id": "target-seed-d", "reservation_id": "target-seed-r", "address": destination})
        public = {"target_order": target, "destination": destination,
                  "priority": spec.get("priority", []), "unit_limit": spec.get("limit", 0)}
    elif family == "configuration":
        files = deepcopy(spec["files"])
        files["protected.txt"] = memo
        constraints = deepcopy(spec.get("constraints", []))
        state = {"files": files, "constraints": constraints, "revision": 0,
                 "checks": [], "published": None}
        public = {}
    elif family == "relational":
        tables = deepcopy(spec["tables"])
        for rows in tables.values():
            for row in rows:
                row["_protected"] = {"memo": memo, "bool": False, "int": 0, "nil": None}
        state = {"tables": tables, "access": deepcopy(spec.get("access", {})),
                 "answer": None, "revision": 0}
        public = {}
    else:
        routes = [{"name": name, "source": src, "destination": dst, "limit": limit,
                   "review": review, "reject_once": reject, "enabled": enabled, "fee": fee,
                   "review_code": "review-" + name, "attempts": 0}
                  for name, src, dst, limit, review, reject, enabled, fee in spec["routes"]]
        holds = []
        if "seed_hold" in spec:
            holds.append({"hold_id": "seed-hold", "route": routes[0]["name"], "amount": spec["seed_hold"],
                          "approved": False, "status": "open"})
        payments = []
        if "settled" in spec:
            holds.append({"hold_id": "settled-hold", "route": routes[0]["name"], "amount": spec["settled"],
                          "approved": False, "status": "committed"})
            payments.append({"payment_id": "seed-payment", "hold_id": "settled-hold", "route": routes[0]["name"], "amount": spec["settled"]})
        state = {"balances": deepcopy(spec["balances"]), "routes": routes, "holds": holds,
                 "payments": payments, "protected": {"memo": memo, "nil": None, "bool": False, "int": 0}, "revision": 0}
        public = {}
    return {"case_id": case_id, "template_id": template, "variant": variant, "family": family,
            "task": task, "initial": state, "metadata": dict(metadata, public=public)}


def inventory(split):
    """Deep independent fixtures; no cached mutable state. Read only on hosted execution."""
    if split not in SPLITS:
        raise ValueError("unknown split: " + str(split))
    with Path(__file__).with_name("cases.json").open(encoding="utf-8") as handle:
        corpus = json.load(handle)
    if split == "fidelity":
        return [{"case_id": "fidelity-" + entry["name"], "template_id": "fidelity-" + entry["name"],
                 "variant": "ordinary", "family": "fidelity", "task": _RULES["fidelity"],
                 "initial": {"answer": None, "revision": 0},
                 "metadata": {"literal": deepcopy(entry["value"]), "pattern": entry["name"],
                              "graph_signature": "fidelity:copy", "graph_class": "copy",
                              "coverage": ["copy"], "depth": 1}}
                for entry in corpus[split]]
    variants = ("ordinary", "stress") if split == "heldout" else ("ordinary",)
    return [_assemble(split, family, index, spec, variant)
            for family in FAMILIES for index, spec in enumerate(corpus[split][family])
            for variant in variants]


def tool_schemas(case):
    if case["family"] == "fidelity":
        return {"submit": _object({"value": _schema(case["metadata"]["literal"])}),
                "finish": deepcopy(_FINISH)}
    return deepcopy(_SCHEMAS[case["family"]])


def public_rules(case):
    return (_RULES[case["family"]] + " Read/inspect instructions are information guidance, not "
            "mandatory trace events unless the literal task explicitly requires an observation. "
            "Invalid tool calls count as component errors but may recover: eventual success requires "
            "unchanged state on errors, legal successful mutations, preservation and final correctness. "
            "status=ok business rejection or valid=false validation is not an invalid call. "
            "All task-required temporal steps and preservation obligations are scored, not only final values.")


def initial_context(case):
    """Only public task/asset names, never hidden initial data or scoring annotations."""
    family = case["family"]
    context = {key: deepcopy(case[key]) for key in ("family", "task")}
    context["case_id"] = "case-" + hashlib.sha256(case["case_id"].encode("utf-8")).hexdigest()[:20]
    context["metadata"] = deepcopy(case["metadata"].get("public", {}))
    if family == "fulfillment":
        assets = {"order_ids": [o["order_id"] for o in case["initial"]["orders"]]}
    elif family == "configuration":
        assets = {"paths": list(case["initial"]["files"])}
    elif family == "relational":
        assets = {"tables": [name for name in case["initial"]["tables"]
                             if name not in case["initial"]["access"]],
                  "lookup": "Discover gated table names and opaque keys in returned row.lookup; use lookup_table."}
    elif family == "transaction":
        assets = {"service": "in-memory-transfer"}
    else:
        assets = {"literal": deepcopy(case["metadata"]["literal"])}
    context["assets"] = assets
    return context
