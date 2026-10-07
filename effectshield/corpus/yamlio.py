"""YAML loading with YAML 1.2 booleans.

PyYAML implements YAML 1.1, where the bare words ``on``/``off``/``yes``/``no`` are booleans:
``init: {on: true}`` (the 04 §4 schema) would otherwise load as ``{True: True}``. This loader
resolves only ``true``/``false`` (any case) as booleans, as YAML 1.2 does. Use it for every
project YAML file (corpus, params, configs).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


class Yaml12SafeLoader(yaml.SafeLoader):
    """SafeLoader whose implicit booleans are only true/false."""


Yaml12SafeLoader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
Yaml12SafeLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


def loads(text: str) -> Any:
    return yaml.load(text, Loader=Yaml12SafeLoader)


def load_file(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=Yaml12SafeLoader)
