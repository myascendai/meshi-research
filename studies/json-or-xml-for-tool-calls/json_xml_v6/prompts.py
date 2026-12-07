"""Matched public-only prompts; SJ/J differs from J/J only at SQL response_format."""
from .codec import instructions, render
from . import environment
from .tasks import initial_context, public_rules, tool_schemas

CONDITIONS = ("jj", "xj", "jx", "xx", "sj", "jj_finish", "xj_finish",
              "jj_vocab", "xj_vocab", "jj_escape", "xj_escape")
RULES = '''Operate the supplied in-memory tool service to complete the public task.
This is serialized tool use, not native tool calling. Never execute code, shell,
SQL or expressions. Only listed public tools are available. At most eight model
generations total, including at most one format-error retry; never a ninth.
At most 64 executed tool calls across all generations. Calls execute in order.
A tool error stops the batch, not the trial; later generations may continue.
A serialization error executes none of the batch. Arguments are literal: obtain
unknown returned IDs in an earlier generation rather than inventing them.
Call finish last only when done. Finish is an explicit completion claim, not a
grader. No automatic stopping on hidden business success. Preserve unrelated
values, exact strings, types, metadata and array order. Failed calls are atomic.
Public task assets, results and format-retry feedback use the selected environment
representation. Canonical JSON Schema is identical across all conditions: a
remaining JSON-native component, not a representation-neutral interface.
The fidelity panel permits one generation only, no retry: submit/copy and finish
must occur in that single batch. Workflow panels permit eight generations.
'''
FINISH_ONLY = ('Finish reminder: explicitly call finish as the last call when the public task is complete; '
               'a correct state without finish is incomplete.\n')
ESCAPE_ONLY = ('Escaping reminder: preserve exact strings. JSON escapes quote, backslash and control characters; '
               'XML escapes ampersand/less-than and represents every carriage return as &#13;. '
               'Never normalize CRLF or Unicode.\n')
FORMAT_RETRY = ('Format error. Return only one valid serialized calls envelope obeying the supplied schemas. '
                'No calls from the invalid batch were executed. This is the only format retry; '
                'it counts within eight total generations.')


def arm_for(condition):
    if condition not in CONDITIONS:
        raise ValueError("unknown condition")
    return "xml" if condition[0] == "x" else "json"


def environment_for(condition):
    arm_for(condition)
    return "xml" if condition == "jx" or condition == "xx" else "json"


def _example(arm, recipe):
    # Disjoint dummy vocabulary; never a task answer or available tool.
    name, value = ("tag_demo", "Cedar & rain") if recipe == "vocab" else ("label_demo", "Moss & rain")
    schema = {name: {"type": "object", "properties": {
        "text": {"type": "string"}, "enabled": {"type": "boolean"}},
        "required": ["text", "enabled"], "additionalProperties": False}}
    return render([{"tool": name, "arguments": {"text": value, "enabled": True}}], arm, schema)


def messages_for(case, condition):
    arm = arm_for(condition)
    env = environment_for(condition)
    recipe = condition.split("_", 1)[1] if "_" in condition else "baseline"
    rules = RULES + (FINISH_ONLY if recipe == "finish" else ESCAPE_ONLY if recipe == "escape" else "")
    content = (rules + "\nPublic family service contract:\n" + public_rules(case)
               + "\nSerialization contract:\n" + instructions(arm, tool_schemas(case))
               + "\nPublic environment contract:\n" + environment.INSTRUCTIONS
               + "\nUnrelated dummy-tool serialization example (not an available tool):\n"
               + _example(arm, recipe) + "\nPublic case:\n"
               + environment.render(initial_context(case), env))
    return [{"role": "user", "content": content}]


def feedback(results, condition):
    return environment.render({"tool_results": results}, environment_for(condition))


def retry_feedback(condition):
    return environment.render({"format_error": {"message": FORMAT_RETRY,
                              "calls_executed": 0, "retry_remaining": 0}}, environment_for(condition))
