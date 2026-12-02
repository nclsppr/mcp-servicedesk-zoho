"""Shrink ServiceDesk Plus API responses before they are returned to the model.

A raw response is mostly made of empty values, attributes that only serve the web UI and full
user records repeated for every reference. Removing them cuts a result by about two thirds
without losing anything a caller acts on. The unmodified response stays available: see to_text.
"""

import json
import re
from typing import Any

# Attributes that only serve the web UI
NOISE_KEYS = frozenset({"profile_pic", "image_token"})

# The display color of a status, a priority, a change type...; any other "color" is data and is kept
_CSS_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}$")

# What is kept of a user that is referenced by another record
USER_KEYS = ("id", "name", "email_id")

# Parts of list_info that only repeat the request
LIST_INFO_ECHO = frozenset({"fields_required", "search_criteria", "sort_field", "sort_order", "get_total_count"})

# Depth at which a record's own fields sit: the response (0) holds the record (1), which holds its fields (2)
_FIELD_DEPTH = 2

_EMPTY = (None, "", [], {})

_TAG = re.compile(r"""<[a-zA-Z](?:[^>"']|"[^"]*"|'[^']*')*>""")
# One attribute of a tag, with its value: a quoted value is consumed whole, whatever it contains
_ATTRIBUTE = re.compile(r"""\s+([^\s=>/"']+)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>"']+))?""")
_STYLING_TAG = re.compile(r"""</?(?:span|font)\b(?:[^>"']|"[^"]*"|'[^']*')*>""", re.IGNORECASE)
_STYLING_ATTRIBUTES = ("style", "class")


def _without_styling(tag: "re.Match[str]") -> str:
    return _ATTRIBUTE.sub(
        lambda attribute: "" if attribute.group(1).lower() in _STYLING_ATTRIBUTES else attribute.group(0),
        tag.group(0),
    )


def clean_html(text: str) -> str:
    """Remove inline styling from HTML: style and class attributes, and <span>/<font> wrappers.

    The structure (blocks, lists, links, tables, bold...) and the text are kept. Attributes are
    only removed inside tags, so a text that merely mentions class="x" is left alone.
    """
    if "<" not in text:
        return text
    return _TAG.sub(_without_styling, _STYLING_TAG.sub("", text))


def _is_success(status: Any) -> bool:
    """True when a response_status (an object, or a list of them for list calls) only reports success"""
    entries = status if isinstance(status, list) else [status]
    return bool(entries) and all(isinstance(e, dict) and e.get("status") == "success" for e in entries)


def _compact(value: Any, depth: int) -> Any:
    if isinstance(value, dict):
        if depth >= _FIELD_DEPTH and "email_id" in value and "id" in value:
            # A user referenced by a record: its identity is enough
            return {key: value[key] for key in USER_KEYS if value.get(key) not in _EMPTY}
        result = {}
        for key, item in value.items():
            if key in NOISE_KEYS or (key == "color" and isinstance(item, str) and _CSS_COLOR.match(item)):
                continue
            if key == "short_description" and isinstance(item, str):
                # An excerpt made by stripping the HTML of the description: its line breaks mean nothing
                item = " ".join(item.split())
            item = _compact(item, depth + 1)
            # An empty list at the top is an answer ("no such tickets"), not a missing value
            if item in _EMPTY and not (depth == 0 and item == []):
                continue
            result[key] = item
        if "description" in result:
            # short_description is the beginning of description as plain text
            result.pop("short_description", None)
        return result
    if isinstance(value, list):
        items = (_compact(item, depth) for item in value)
        return [item for item in items if item not in _EMPTY]
    if isinstance(value, str):
        return clean_html(value)
    return value


def compact(result: Any) -> Any:
    """Return a smaller copy of an API response:

    - empty values (null, "", [], {}) are left out, except an empty list of results;
    - the response_status is left out when it only reports success and something else is returned;
    - UI-only attributes are left out (pictures, image tokens, display colors);
    - a user referenced by a record is reduced to id, name and email_id
      (a user that is the record itself, as in a list of users, is kept whole);
    - inline styling is removed from HTML;
    - short_description is left out when the full description is there, and put on one line otherwise;
    - list_info keeps the paging state (has_more_rows, start_index, row_count...) without the echo of the request.
    """
    if not isinstance(result, dict):
        return _compact(result, 0)
    content = dict(result)
    if _is_success(content.get("response_status")):
        del content["response_status"]
    if isinstance(content.get("list_info"), dict):
        content["list_info"] = {key: item for key, item in content["list_info"].items() if key not in LIST_INFO_ECHO}
    # A response that only carries its status (a deletion for example) keeps it
    return _compact(content, 0) or _compact(result, 0)


def to_text(result: Any, raw: bool = False) -> str:
    """Serialize a tool result as JSON without whitespace; raw=True keeps the API response unmodified"""
    return json.dumps(result if raw else compact(result), ensure_ascii=False, separators=(",", ":"))
