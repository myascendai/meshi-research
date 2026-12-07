"""Strict shared-domain codecs. No repair, coercion, external resources or execution."""
from __future__ import annotations

import json
import re
from xml.etree.ElementTree import Element
from xml.parsers import expat
from xml.sax.saxutils import escape

MAX_BYTES = 1024 * 1024
MAX_CALLS = 64
# ponytail: bounded trees, not streaming documents; raise only with audited resource bounds.
MAX_DEPTH = 64
MAX_VALUE_DEPTH = 16
MAX_NODES = 65536
_INTEGER = re.compile(r"(?:0|-?[1-9][0-9]*)\Z", re.ASCII)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z", re.ASCII)


class FormatError(ValueError):
    def __init__(self, message, stage):
        if stage not in ("parser", "contract"):
            raise ValueError(stage)
        self.stage = stage
        super().__init__(message)


def _fail(message):
    raise FormatError(message, "contract")


def _domain(value, depth=0, budget=None):
    if budget is None:
        budget = [MAX_NODES // 3]
    budget[0] -= 1
    if depth > MAX_VALUE_DEPTH or budget[0] < 0:
        _fail("tree exceeds supported contract")
    if type(value) is str:
        if any(not (ord(c) in (9, 10, 13) or 0x20 <= ord(c) <= 0xD7FF
                       or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF)
               for c in value):
            _fail("strings must contain XML 1.0 legal Unicode scalars")
    elif type(value) is dict:
        for key, child in value.items():
            if type(key) is not str:
                _fail("object keys must be strings")
            _domain(key, depth + 1, budget)
            _domain(child, depth + 1, budget)
    elif type(value) is list:
        for child in value:
            _domain(child, depth + 1, budget)
    elif type(value) is int:
        if not -9007199254740991 <= value <= 9007199254740991:
            _fail("integer exceeds shared exact range +/-9007199254740991")
    elif value is not None and type(value) is not bool:
        _fail("only object, array, string, integer, boolean and null are supported")


def _validate(value, schema):
    kind = schema["type"]
    actual = {dict: "object", list: "array", str: "string", int: "integer",
              bool: "boolean", type(None): "null"}.get(type(value))
    if actual not in (kind if type(kind) is list else [kind]):
        _fail("value does not have its schema-directed type")
    if "enum" in schema and not any(_json(value) == _json(v) for v in schema["enum"]):
        _fail("value is outside enum")
    if actual == "object":
        properties = schema["properties"]
        if set(value) - set(properties) or set(schema.get("required", [])) - set(value):
            _fail("object has unknown or missing required fields")
        for key, child in value.items():
            _validate(child, properties[key])
    elif actual == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", MAX_BYTES):
            _fail("array length outside schema bounds")
        for child in value:
            _validate(child, schema["items"])
    elif actual == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_BYTES):
            _fail("string length outside schema bounds")
    elif actual == "integer":
        if ("minimum" in schema and value < schema["minimum"] or
                "maximum" in schema and value > schema["maximum"]):
            _fail("integer outside schema bounds")


def _calls(calls, schemas):
    _domain({"calls": calls})
    if type(calls) is not list or not 1 <= len(calls) <= MAX_CALLS:
        _fail("calls must be a nonempty array of at most 64 calls")
    for call in calls:
        if type(call) is not dict or set(call) != {"tool", "arguments"}:
            _fail("each call has exactly tool and arguments")
        if type(call["tool"]) is not str or call["tool"] not in schemas:
            _fail("unknown tool")
        if type(call["arguments"]) is not dict:
            _fail("arguments must be an object")
        _validate(call["arguments"], schemas[call["tool"]])
    if any(call["tool"] == "finish" for call in calls[:-1]):
        _fail("finish must be the last call in a batch")
    return calls


def validate_arguments(tool, arguments, schemas):
    _calls([{"tool": tool, "arguments": arguments}], schemas)


def structured_schema(schemas):
    """Decoder projection only; common parser retains all public bounds."""
    def project(schema):
        result = {key: value for key, value in schema.items()
                  if key in {"type", "properties", "required", "items", "enum"}}
        if schema.get("type") == "object":
            properties = schema["properties"]
            if set(schema.get("required", [])) != set(properties):
                raise ValueError("decoder projection requires all public object properties required")
            result.update(properties={key: project(value) for key, value in properties.items()},
                          required=list(properties), additionalProperties=False)
        if "items" in schema:
            result["items"] = project(schema["items"])
        return result
    variants = [{"type": "object", "properties": {
        "tool": {"type": "string", "enum": [tool]}, "arguments": project(arguments)},
        "required": ["tool", "arguments"], "additionalProperties": False}
        for tool, arguments in schemas.items()]
    return {"type": "object", "properties": {"calls": {
        "type": "array", "items": {"anyOf": variants}}},
        "required": ["calls"], "additionalProperties": False}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _bounded(text):
    if type(text) is not str:
        raise FormatError("input must be text", "parser")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError as exc:
        raise FormatError("input is not UTF-8 scalar text", "parser") from exc
    if size > MAX_BYTES:
        raise FormatError("input exceeds 1MiB; never truncated", "parser")


def _integer(value):
    if _INTEGER.fullmatch(value) is None:
        _fail("integer requires canonical signed decimal digits")
    try:
        return int(value)
    except ValueError as exc:
        raise FormatError("integer exceeds supported decimal conversion", "contract") from exc


def _json_read(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                _fail("duplicate JSON object key")
            result[key] = value
        return result
    def noninteger(value):
        _fail("only integer numeric tokens are supported")
    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_int=_integer,
                           parse_float=noninteger, parse_constant=noninteger)
        _domain(value)
        return value
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, FormatError):
            raise
        raise FormatError(str(exc), "parser") from exc


def _xml_root(text):
    """Expat rejects forbidden constructs before expansion; bounded tree construction."""
    _bounded(text)
    parser = expat.ParserCreate(encoding="UTF-8")
    stack, roots = [], []
    nodes = 0
    def forbidden(*args):
        raise FormatError("DTD, entities, comments and processing instructions forbidden", "parser")
    def declaration(version, encoding, standalone):
        if version != "1.0" or encoding and encoding.upper() not in ("UTF-8", "UTF8"):
            forbidden()
    def start(name, attrs):
        nonlocal nodes
        nodes += 1
        if len(stack) >= MAX_DEPTH or nodes > MAX_NODES:
            raise FormatError("XML tree exceeds supported bounds", "parser")
        if ":" in name or any(":" in key or key == "xmlns" for key in attrs):
            _fail("XML namespaces forbidden")
        node = Element(name, attrs)
        if stack:
            stack[-1].append(node)
        else:
            roots.append(node)
        stack.append(node)
    def data(value):
        if stack:
            node = stack[-1]
            if len(node):
                node[-1].tail = (node[-1].tail or "") + value
            else:
                node.text = (node.text or "") + value
        elif value.strip():
            forbidden()
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: stack.pop()
    parser.CharacterDataHandler = data
    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.ProcessingInstructionHandler = forbidden
    parser.CommentHandler = forbidden
    try:
        parser.Parse(text.encode("utf-8"), True)
    except (expat.ExpatError, UnicodeError, RecursionError) as exc:
        raise FormatError(str(exc), "parser") from exc
    if len(roots) != 1:
        _fail("exactly one XML root required")
    return roots[0]


def _attrs(element, expected=None):
    if element.attrib != (expected or {}):
        _fail("unexpected XML attributes")


def _children(element):
    if element.text and element.text.strip(" \t\r\n"):
        _fail("mixed structural XML text")
    for child in element:
        if child.tail and child.tail.strip(" \t\r\n"):
            _fail("mixed structural XML text")
    return list(element)


def _fields(element, allowed, required):
    _attrs(element)
    result = {}
    for child in _children(element):
        if child.tag not in allowed or child.tag in result:
            _fail("unknown or duplicate XML field")
        result[child.tag] = child
    if required - set(result):
        _fail("missing required XML field")
    return result


def _text(element):
    _attrs(element)
    if len(element):
        _fail("scalar contains XML children")
    return element.text or ""


def _read(element, schema):
    kinds = schema["type"] if type(schema["type"]) is list else [schema["type"]]
    if element.attrib:
        if "null" not in kinds or element.attrib != {"nil": "true"} or len(element) or element.text:
            _fail('null requires nil="true", no children or text')
        return None
    nonnull = [kind for kind in kinds if kind != "null"]
    if len(nonnull) != 1:
        _fail('null requires nil="true"')
    kind = nonnull[0]
    if kind == "object":
        fields = _fields(element, set(schema["properties"]), set(schema.get("required", [])))
        return {key: _read(child, schema["properties"][key]) for key, child in fields.items()}
    if kind == "array":
        _attrs(element)
        children = _children(element)
        if any(child.tag != "item" for child in children):
            _fail("array children must be item elements")
        return [_read(child, schema["items"]) for child in children]
    value = _text(element)
    if kind == "string":
        return value
    if kind == "integer":
        return _integer(value)
    if kind == "boolean":
        if value not in ("true", "false"):
            _fail("boolean must be true or false")
        return value == "true"
    _fail("unsupported XML schema type")


def parse(text, arm, schemas):
    _bounded(text)
    if arm == "json":
        root = _json_read(text)
        if type(root) is not dict or set(root) != {"calls"}:
            _fail("JSON root has exactly calls")
        calls = root["calls"]
    elif arm == "xml":
        root = _xml_root(text)
        if root.tag != "calls":
            _fail("XML root must be calls")
        _attrs(root)
        calls = []
        for element in _children(root):
            if element.tag != "call":
                _fail("calls contains only call elements")
            fields = _fields(element, {"tool", "arguments"}, {"tool", "arguments"})
            tool = _text(fields["tool"])
            if tool not in schemas:
                _fail("unknown tool")
            calls.append({"tool": tool, "arguments": _read(fields["arguments"], schemas[tool])})
    else:
        raise ValueError("arm must be json or xml")
    return _calls(calls, schemas)


def _escape(value):
    # XML normalizes literal CR; character references retain CR and CRLF byte-for-byte.
    return escape(value).replace("\r", "&#13;")


def _write(name, value):
    # ponytail: call-schema keys must be XML-safe; arbitrary data keys use entries, not schema unions.
    if _NAME.fullmatch(name) is None:
        raise ValueError("schema property is not an XML-safe field name")
    if value is None:
        return '<' + name + ' nil="true"/>'
    if type(value) is dict:
        body = "".join(_write(key, value[key]) for key in sorted(value))
    elif type(value) is list:
        body = "".join(_write("item", child) for child in value)
    elif type(value) is bool:
        body = "true" if value else "false"
    else:
        body = _escape(str(value))
    return "<" + name + ">" + body + "</" + name + ">"


def render(calls, arm, schemas):
    _calls(calls, schemas)
    if arm == "json":
        text = _json({"calls": calls})
    elif arm == "xml":
        text = "<calls>" + "".join("<call>" + _write("tool", call["tool"]) +
                                      _write("arguments", call["arguments"]) + "</call>" for call in calls) + "</calls>"
    else:
        raise ValueError("arm must be json or xml")
    _bounded(text)
    return text


def instructions(arm, schemas):
    common = ('Return 1..64 calls, never exceeding 64 executed calls across the trial. '
              'Each has exactly tool and arguments; arguments obey the closed tool schemas. '
              'Null, missing, empty string, empty array, integer and boolean are distinct. '
              'Preserve Unicode and whitespace exactly. XML 1.0 legal Unicode scalars only; no floats. '
              'Integers are bounded to -9007199254740991..9007199254740991. '
              'Maximum UTF-8 response 1MiB; shared value nesting at most 16 and at most 21845 value/key nodes. '
              'Call-schema property names are XML-safe; arbitrary data keys travel as entries with key strings. '
              'No Markdown fences, explanation, repair, duplicate fields or extra content. ')
    if arm == "json":
        form = ('Output only {"calls":[{"tool":"tool_name","arguments":{...}}]}. '
                'Use native JSON types. Integers use canonical decimal integer tokens, not fractions/exponents. ')
    elif arm == "xml":
        form = ('Output only XML 1.0 <calls><call><tool>tool_name</tool><arguments>...</arguments></call></calls>. '
                'Object properties are named elements; array entries are repeated item elements. '
                'Types are schema-directed: strings are exact element text, booleans true/false, '
                'integers canonical signed decimal (0 or -?[1-9][0-9]*), null an empty element with nil="true". '
                'Empty string/object/array are empty elements of their schema type. '
                'Escape ampersands and less-than; encode every carriage return as &#13; to preserve CR/CRLF. '
                'No DTD, external resources, comments, processing instructions, namespaces, mixed structural text, '
                'or attributes except nil="true". UTF-8 only. ')
    else:
        raise ValueError("arm must be json or xml")
    return common + form + '\nTool argument schemas (canonical JSON Schema held fixed in every condition):\n' + _json(schemas)
