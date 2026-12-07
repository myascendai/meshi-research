"""Typed public environments: JSON or XML entries, never schema-directed coercion."""
from .codec import (FormatError, _attrs, _bounded, _children, _domain, _escape,
                    _fail, _integer, _json, _json_read, _text, _xml_root)


def _write(value):
    kind = {dict: "object", list: "array", str: "string", int: "integer",
            bool: "boolean", type(None): "null"}[type(value)]
    if kind == "object":
        body = "".join("<entry><key>" + _escape(key) + "</key>" + _write(value[key]) + "</entry>"
                       for key in sorted(value))
    elif kind == "array":
        body = "".join(_write(child) for child in value)
    elif kind == "null":
        body = ""
    elif kind == "boolean":
        body = "true" if value else "false"
    else:
        body = _escape(str(value))
    return "<" + kind + ">" + body + "</" + kind + ">"


def _read(element):
    _attrs(element)
    if element.tag == "object":
        result = {}
        for entry in _children(element):
            if entry.tag != "entry":
                _fail("object contains only entries")
            _attrs(entry)
            children = _children(entry)
            if len(children) != 2 or children[0].tag != "key":
                _fail("entry requires key then one typed value")
            key = _text(children[0])
            if key in result:
                _fail("duplicate XML object key")
            result[key] = _read(children[1])
        return result
    if element.tag == "array":
        return [_read(child) for child in _children(element)]
    value = _text(element)
    if element.tag == "string":
        return value
    if element.tag == "integer":
        return _integer(value)
    if element.tag == "boolean":
        if value not in ("true", "false"):
            _fail("boolean must be true or false")
        return value == "true"
    if element.tag == "null" and value == "":
        return None
    _fail("unknown typed element or nonempty null")


def render(value, arm):
    _domain(value)
    if arm == "json":
        text = _json(value)
    elif arm == "xml":
        text = _write(value)
    else:
        raise ValueError("arm must be json or xml")
    _bounded(text)
    return text


def parse(text, arm):
    _bounded(text)
    if arm == "json":
        return _json_read(text)
    if arm != "xml":
        raise ValueError("arm must be json or xml")
    value = _read(_xml_root(text))
    _domain(value)
    return value


INSTRUCTIONS = ('Public environments use typed XML: object contains entry elements, each with key '
                'string text followed by one typed value; array contains typed values in order; '
                'scalar tags are string, integer, boolean, null. Keys may be arbitrary strings. '
                'Character reference &#13; preserves carriage returns; no Unicode or newline normalization. '
                'This public-environment grammar is distinct from schema-directed call XML.')
