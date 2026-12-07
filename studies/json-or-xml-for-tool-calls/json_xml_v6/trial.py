"""Bounded orchestration; grading offline, paid admission and complete SQL bounds hosted."""
from copy import deepcopy
import json
from time import monotonic

from .codec import FormatError, parse
from .prompts import arm_for, feedback, messages_for, retry_feedback
from .runtime import Workflow
from .tasks import tool_schemas

MAX_GENERATIONS = 8
MAX_TOOL_CALLS = 64
TRIAL_DEADLINE_SECONDS = 1500
# Admission reserve: query timeout180 + terminal-query proof30; not a blocking-I/O kill guarantee.
DEADLINE_ADMISSION_MARGIN_SECONDS = 210
MAX_PROMPT_BYTES = 65536


def prompt_bytes(messages):
    """History-only lower bound. Hosted must bound its entire SQL/schema serialization."""
    return len("\n".join(message["role"] + ":\n" + message["content"] for message in messages).encode("utf-8"))


def run_trial(item, case, exchange, emit):
    """exchange(item,messages,turn), upstream persisted first; never redispatch unknowns.

    dispatch_not_attempted exceptions emit resumable boundary evidence, then propagate.
    They do not consume a generation. Other exchange exceptions consume one attempted
    generation, remain unknown, never get a format retry.
    """
    started = monotonic()
    condition = item["condition"]
    arm = arm_for(condition)
    fidelity = item.get("panel") == "fidelity"
    maximum = 1 if fidelity else MAX_GENERATIONS
    workflow = Workflow(case)
    schemas = tool_schemas(case)
    messages = messages_for(case, condition)
    counts = {"generations": 0, "format_failures": 0, "tool_calls": 0, "tool_failures": 0}
    trace = []
    unknown = False
    stop_reason = "fidelity_single_turn" if fidelity else "generation_limit"

    def elapsed():
        return monotonic() - started

    def event(kind, turn, **values):
        record = {"type": kind, "trial_id": item["trial_id"], "turn": turn,
                  "elapsed_seconds": elapsed(), **deepcopy(values)}
        emit(record)
        return record

    def expired():
        return elapsed() >= TRIAL_DEADLINE_SECONDS

    event("initial_messages", 0, messages=messages, limits={
        "max_generations": maximum, "max_tool_calls": MAX_TOOL_CALLS,
        "trial_deadline_seconds": TRIAL_DEADLINE_SECONDS,
        "deadline_admission_margin_seconds": DEADLINE_ADMISSION_MARGIN_SECONDS,
        "deadline_policy": "admission_cutoff_not_strict_kill", "panel": item.get("panel")})
    for turn in range(1, maximum + 1):
        if expired():
            stop_reason = "trial_deadline"
            break
        if counts["tool_calls"] >= MAX_TOOL_CALLS:
            stop_reason = "tool_call_limit"
            break
        size = prompt_bytes(messages)
        if size > MAX_PROMPT_BYTES:
            stop_reason = "prompt_byte_limit"
            break
        if TRIAL_DEADLINE_SECONDS - elapsed() < DEADLINE_ADMISSION_MARGIN_SECONDS:
            stop_reason = "trial_deadline"
            break
        try:
            response = exchange(deepcopy(item), deepcopy(messages), turn)
        except Exception as exc:
            if getattr(exc, "dispatch_not_attempted", False) is True:
                resource_limit = getattr(exc, "resource_limit", None)
                event("trial_boundary", counts["generations"], attempted_turn=turn,
                      counts=counts, trace=trace, finalstate=workflow.snapshot(),
                      finished=workflow.finished, unknown=resource_limit is None, evaluable=False,
                      stop_reason="resource_limit" if resource_limit is not None else "dispatch_not_attempted",
                      resource_limit=resource_limit, messages=messages, error=type(exc).__name__)
                raise
            response = {"unknown": True, "error": type(exc).__name__}
        counts["generations"] += 1
        if type(response) is dict and response.get("unknown") is True:
            unknown = True
            stop_reason = "unknown"
            event("generation", turn, response=response, source_kind="unknown", prompt_bytes=size)
            break
        if type(response) is str:
            text, source = response, "text"
        elif type(response) is dict and "structured" in response:
            source = "structured_service_object"
            try:
                text = json.dumps(response["structured"], ensure_ascii=False,
                                  sort_keys=True, separators=(",", ":"), allow_nan=False)
            except (ValueError, TypeError, RecursionError):
                unknown = True
                stop_reason = "invalid_service_response"
                event("generation", turn, response={"unknown": True, "error": stop_reason},
                      source_kind="unknown", prompt_bytes=size)
                break
        else:
            unknown = True
            stop_reason = "invalid_service_response"
            event("generation", turn, response={"unknown": True, "error": stop_reason},
                  source_kind="unknown", prompt_bytes=size)
            break
        event("generation", turn, response=text, source_kind=source, prompt_bytes=size)
        messages.append({"role": "assistant", "content": text})
        if expired():
            stop_reason = "trial_deadline"
            break
        try:
            if source == "structured_service_object" and arm != "json":
                raise FormatError("structured service objects require JSON condition", "contract")
            calls = parse(text, arm, schemas)
        except FormatError as exc:
            counts["format_failures"] += 1
            event("parsefail", turn, stage=exc.stage, error=str(exc))
            if fidelity:
                break
            if counts["format_failures"] > 1:
                stop_reason = "format_retry_limit"
                break
            if turn == maximum:
                break
            if expired():
                stop_reason = "trial_deadline"
                break
            content = retry_feedback(condition)
            messages.append({"role": "user", "content": content})
            event("feedback", turn, content=content, feedback_kind="format_retry")
            continue
        results = []
        for index, call in enumerate(calls):
            if expired():
                stop_reason = "trial_deadline"
                break
            if counts["tool_calls"] >= MAX_TOOL_CALLS:
                stop_reason = "tool_call_limit"
                break
            result = workflow.call(call["tool"], call["arguments"])
            counts["tool_calls"] += 1
            entry = {"turn": turn, "call_index": index, **deepcopy(workflow.trace[-1])}
            trace.append(entry)
            event("tool_result", turn, **{key: value for key, value in entry.items() if key != "turn"})
            results.append({"call_index": index, "tool": call["tool"], "result": result})
            if result["status"] == "error":
                counts["tool_failures"] += 1
                break
        if expired():
            stop_reason = "trial_deadline"
            break
        if workflow.finished:
            stop_reason = "finished"
            break
        if counts["tool_calls"] >= MAX_TOOL_CALLS:
            stop_reason = "tool_call_limit"
            break
        if turn < maximum:
            content = feedback(results, condition)
            messages.append({"role": "user", "content": content})
            event("feedback", turn, content=content, feedback_kind="tool_results")
    return event("trial_result", counts["generations"], case_id=case["case_id"],
                 condition=condition, trace=trace, finalstate=workflow.snapshot(),
                 finished=workflow.finished, model_finished=workflow.finished,
                 evaluable=not unknown, unknown=unknown, counts=counts,
                 stop_reason=stop_reason)
