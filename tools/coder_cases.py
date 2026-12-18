"""Developer-only local test input generation. No generated code or application records."""
import json

from tools.reasoning_eval import _request

MODEL = "qwen2.5-coder:7b"
PIN = "dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364"
ALLOWED = frozenset("model created_at response done done_reason context total_duration load_duration "
                    "prompt_eval_count prompt_eval_cached_count prompt_eval_duration eval_count eval_duration".split())


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _parse(raw):
    def invalid(_):
        raise ValueError("nonfinite number")
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=invalid)
    if type(value) is not dict:
        raise ValueError("object required")
    return value


def decode(text, fields):
    if type(text) is not str or not 1 <= len(text) <= 4096:
        raise ValueError("invalid case envelope")
    obj = _parse(text)
    if set(obj) != {"cases"} or type(obj["cases"]) is not list or len(obj["cases"]) != 3:
        raise ValueError("three cases required")
    rows = []
    for case in obj["cases"]:
        if type(case) is not dict or set(case) != set(fields):
            raise ValueError("invalid test fields")
        row = tuple(case[key] for key in fields)
        if any(type(n) is not int or not 0 <= n <= 10000 for n in row):
            raise ValueError("invalid test number")
        rows.append(row)
    return rows


def _check():
    inventory = _parse(_request("/api/tags").decode("utf-8"))
    rows = inventory.get("models")
    if set(inventory) != {"models"} or type(rows) is not list or len(rows) > 256:
        raise ValueError("unexpected inventory")
    matches = []
    for row in rows:
        if type(row) is not dict:
            raise ValueError("invalid inventory row")
        if MODEL in (row.get("name"), row.get("model")):
            matches.append((row.get("name"), row.get("model"), row.get("digest")))
    if matches != [(MODEL, MODEL, PIN)]:
        raise ValueError("missing, changed or ambiguous developer model")


def propose(prompt, fields):
    """Send the public test specification only. Existing transport is bounded and loopback-only."""
    case = {"type": "object", "required": list(fields), "additionalProperties": False,
            "properties": {key: {"type": "integer", "minimum": 0, "maximum": 10000} for key in fields}}
    shape = {"type": "object", "required": ["cases"], "additionalProperties": False,
             "properties": {"cases": {"type": "array", "items": case, "minItems": 3, "maxItems": 3}}}
    payload = {"model": MODEL, "prompt": prompt + " Return one JSON object with a cases array of exactly "
               "three objects. Use these keys and only integers in 0..10000. " + ", ".join(fields),
               "stream": False, "format": shape, "keep_alive": 0,
               "options": {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_predict": 384, "num_thread": 3}}
    _check()
    wire = _request("/api/generate", json.dumps(payload).encode())
    _check()
    reply = _parse(wire.decode("utf-8"))
    if (set(reply) - ALLOWED or reply.get("done") is not True or
            reply.get("model") != MODEL or reply.get("done_reason") != "stop"):
        raise ValueError("incomplete or unexpected generation")
    return decode(reply.get("response"), fields)
