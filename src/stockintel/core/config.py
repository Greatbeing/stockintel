"""配置读取：兼容 v1 的简单两级 YAML（零依赖），并支持 .json / .toml。

遇到不支持的写法直接报错，避免静默误读配置。
"""

import json
from pathlib import Path

from .errors import BuildError


def parse_scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    return value


def _load_simple_yaml(path):
    root = {}
    stack = [(-1, root)]
    with open(path, encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, 1):
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            if "\t" in raw[: len(raw) - len(raw.lstrip())]:
                raise BuildError("config line %d: tab indentation is not supported" % lineno)
            indent = len(raw) - len(raw.lstrip(" "))
            text = raw.strip()
            key, sep, value = text.partition(":")
            if not sep or not key.strip():
                raise BuildError("config line %d: expected 'key: value'" % lineno)
            key = key.strip()
            while stack and indent <= stack[-1][0]:
                stack.pop()
            parent = stack[-1][1]
            if value.strip() == "":
                child = {}
                parent[key] = child
                stack.append((indent, child))
            else:
                parent[key] = parse_scalar(value)
    return root


def load_config(path):
    path = Path(path)
    if not path.is_file():
        raise BuildError("config not found: %s" % path)
    suffix = path.suffix.lower()
    if suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    if suffix == ".toml":
        try:
            import tomllib  # Python 3.11+
        except ImportError as exc:  # pragma: no cover
            raise BuildError("TOML config needs Python 3.11+; use .yaml or .json") from exc
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    return _load_simple_yaml(path)


def require(mapping, dotted, kind=dict):
    node = mapping
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise BuildError("config missing key: %s" % dotted)
        node = node[part]
    if kind is not None and not isinstance(node, kind):
        raise BuildError("config key %s has wrong type: %s" % (dotted, type(node).__name__))
    return node


def optional(mapping, dotted, default=None):
    try:
        return require(mapping, dotted, None)
    except BuildError:
        return default


def resolve_under(root, value):
    p = Path(str(value)).expanduser()
    return p if p.is_absolute() else Path(root) / p
