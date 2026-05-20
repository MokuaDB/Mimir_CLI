"""
Prompt hardening utilities.

Extracted from runtime.py so that prompt construction concerns
are separate from subprocess management.
"""
from __future__ import annotations

import json


def tag(name: str, content: str) -> str:
    """
    Wrap dynamic content in XML-style delimiters with json.dumps encoding.

    Prevents prompt injection even if content contains </{name}> literals.
    Used consistently for ALL dynamic/untrusted content in every prompt.

    Not sandboxing — contextual hardening for LLM pipelines.
    """
    return f"<{name}>\n{json.dumps(content)}\n</{name}>"
