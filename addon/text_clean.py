# text_clean.py

"""
Sanitize Anki field HTML and markup into clean plain text suitable for
image search queries.

Handles:
- HTML <style>, <script>, <rt>/<rp> (ruby furigana), and <!-- comments -->
- Block-level HTML tags converted to spaces so words never fuse together
- Anki cloze deletions ({{c1::answer}}, {{c1::answer::hint}}, nested clozes,
  and partial/unclosed clozes from editor selections)
- Anki template/mustache tags ({{type:...}}, {{#Field}}, etc.)
- Anki [sound:...] media tags
- Anki LaTeX ([latex], [$], [$$]) and MathJax (\\(...\\), \\[...\\]) wrappers
- CJK furigana bracket notation (e.g. 漢字[かんじ] -> 漢字)
- HTML entities, zero-width characters, and whitespace normalization
"""

from __future__ import annotations

import html
import re
from typing import Callable, Optional

_STYLE_SCRIPT_RE = re.compile(
    r"<(style|script)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_RUBY_ANNOTATION_RE = re.compile(
    r"<(rt|rp)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", flags=re.DOTALL)
_BLOCK_TAG_RE = re.compile(
    r"</?(?:br|div|p|li|tr|td|th|h[1-6]|blockquote|hr|dt|dd|"
    r"section|article|header|footer|ul|ol)\b[^>]*>",
    flags=re.IGNORECASE,
)
_GENERIC_HTML_TAG_RE = re.compile(r"<[!/]?[A-Za-z][^>]*>")
_SOUND_TAG_RE = re.compile(r"\[sound:[^\]]*\]", flags=re.IGNORECASE)

# Innermost Anki cloze deletion: {{c1::answer}} or {{c1::answer::hint}}.
# Disallows nested {{ or }} inside the body so iterative passes peel
# nested clozes from the inside out.
_INNER_CLOZE_RE = re.compile(
    r"\{\{[cC]\d+::((?:(?!\{\{|\}\}).)*?)\}\}",
    flags=re.DOTALL,
)
# Partial cloze left over when a user highlights across a cloze boundary
# in the editor, e.g. "{{c1::mitochondria::organelle" (missing "}}").
_UNCLOSED_CLOZE_RE = re.compile(
    r"\{\{[cC]\d+::((?:(?!\{\{|\}\}).)*)",
    flags=re.DOTALL,
)
# Trailing hint + closing braces when a user highlights starting inside a
# cloze, e.g. "mitochondria::organelle}}".
_TRAILING_CLOZE_HINT_RE = re.compile(r"::[^}]*\}\}")
_STRAY_CLOZE_CLOSE_RE = re.compile(r"\}\}")

# Anki Mustache/template tags (rare in fields, possible when pasted).
_MUSTACHE_SECTION_RE = re.compile(r"\{\{[#/^!][^}]*\}\}")
_MUSTACHE_FILTER_RE = re.compile(
    r"\{\{(?:type|hint|furigana|kana|kanji|text|cloze|tts)(?:\s+[^}:]*)?:[^}]*\}\}",
    flags=re.IGNORECASE,
)

# Anki LaTeX and MathJax wrappers and spans.
_MATH_SPAN_RE = re.compile(
    r"(?:\\\((.*?)\\\)|\\\[(.*?)\\\]|\[latex\](.*?)\[/latex\]|"
    r"\[\$\$\](.*?)\[/\$\$\]|\[\$\](.*?)\[/\$\])",
    flags=re.IGNORECASE | re.DOTALL,
)
_LATEX_WRAPPER_RE = re.compile(
    r"\[/?(?:latex|\$\$?)\]",
    flags=re.IGNORECASE,
)
_MATHJAX_DELIM_RE = re.compile(r"\\[\(\)\[\]]")
_LATEX_TEXT_CMD_RE = re.compile(
    r"\\(?:text|textbf|textit|textrm|textsf|texttt|mathrm|mathbf|mathit|ce)\{([^{}]*)\}"
)
_MATH_SUB_BRACE_RE = re.compile(r"_\{([^{}]*)\}")
_MATH_SUB_CHAR_RE = re.compile(r"(?<=[A-Za-z0-9\)])_([A-Za-z0-9])")

# CJK/Kana furigana brackets, e.g. 日本語[にほんご] or 食[た]べる.
# Requires a preceding CJK or Kana character so English brackets like
# "Vitamin B [12]" are left untouched.
_CJK_FURIGANA_RE = re.compile(
    r"(?<=[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])\[[^\]]+\]"
)

# Zero-width and directional formatting characters frequently inserted by
# QtWebEngine / contenteditable editors.
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")

_MAX_NESTED_PASSES = 20


def _strip_clozes(text: str) -> str:
    """
    Unwrap Anki cloze deletions, keeping the answer text and dropping the
    cloze index and optional hint. Supports nested clozes and partial
    clozes from editor text selections.
    """
    if "{{" not in text and "}}" not in text:
        return text

    # Iteratively peel innermost complete clozes first.
    for _ in range(_MAX_NESTED_PASSES):
        updated = _INNER_CLOZE_RE.sub(
            lambda m: m.group(1).split("::", 1)[0],
            text,
        )
        if updated == text:
            break
        text = updated

    # Handle partial/unclosed opening cloze (e.g. user selected "{{c1::word::hint").
    if "{{" in text:
        text = _UNCLOSED_CLOZE_RE.sub(
            lambda m: m.group(1).split("::", 1)[0],
            text,
        )

    # Handle partial/unmatched closing cloze (e.g. user selected "word::hint}}").
    if "}}" in text and "{{" not in text:
        text = _TRAILING_CLOZE_HINT_RE.sub("", text)
        text = _STRAY_CLOZE_CLOSE_RE.sub("", text)

    return text


def strip_anki_formatting(
    text: Optional[str],
    *,
    html_stripper: Optional[Callable[[str], str]] = None,
) -> str:
    """
    Convert an Anki field or editor selection into a clean, single-line
    plain-text search query.

    Parameters
    ----------
    text:
        Raw field HTML or selected text.
    html_stripper:
        Optional callable (such as `anki.utils.strip_html_media`) used to
        strip HTML and media tags. When omitted, a pure-Python fallback is
        used.
    """
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    if not s:
        return ""

    # 1. Drop non-content HTML blocks before tag stripping so CSS/JS/ruby
    #    readings never leak into the search query.
    s = _STYLE_SCRIPT_RE.sub(" ", s)
    s = _RUBY_ANNOTATION_RE.sub("", s)
    s = _HTML_COMMENT_RE.sub(" ", s)

    # 2. Turn block-level tags into spaces so "<div>cat</div><div>dog</div>"
    #    and "cat<br>dog" become "cat dog" rather than "catdog".
    s = _BLOCK_TAG_RE.sub(" ", s)

    # 3. Strip HTML and [sound:...] via Anki's helper when available,
    #    otherwise fall back to regex + entity unescaping.
    if html_stripper is not None:
        s = html_stripper(s)
        if not isinstance(s, str):
            s = "" if s is None else str(s)
    else:
        s = _SOUND_TAG_RE.sub(" ", s)
        s = _GENERIC_HTML_TAG_RE.sub("", s)

    # Always ensure [sound:...], leftover HTML tags, and HTML entities are
    # cleaned even if a custom/stubbed html_stripper didn't handle them.
    s = _SOUND_TAG_RE.sub(" ", s)
    s = _GENERIC_HTML_TAG_RE.sub("", s)
    s = html.unescape(s)

    # 4. Unwrap Anki cloze deletions (including nested & partial clozes)
    #    and remove Anki Mustache/template tags.
    s = _strip_clozes(s)
    s = _MUSTACHE_SECTION_RE.sub(" ", s)
    s = _MUSTACHE_FILTER_RE.sub(" ", s)

    # 5. Unwrap LaTeX / MathJax spans, simplifying chemical/math subscripts
    #    inside math expressions (e.g. \(AB_3E_2\) -> AB3E2, \(ClF_3\) -> ClF3)
    #    without touching underscores in normal non-math text.
    def _clean_math_span(m: re.Match) -> str:
        inner = next((g for g in m.groups() if g is not None), "")
        for _ in range(_MAX_NESTED_PASSES):
            updated = _LATEX_TEXT_CMD_RE.sub(r"\1", inner)
            if updated == inner:
                break
            inner = updated
        inner = _MATH_SUB_BRACE_RE.sub(r"\1", inner)
        inner = _MATH_SUB_CHAR_RE.sub(r"\1", inner)
        return inner.strip()

    s = _MATH_SPAN_RE.sub(_clean_math_span, s)
    s = _LATEX_WRAPPER_RE.sub(" ", s)
    s = _MATHJAX_DELIM_RE.sub(" ", s)
    for _ in range(_MAX_NESTED_PASSES):
        updated = _LATEX_TEXT_CMD_RE.sub(r"\1", s)
        if updated == s:
            break
        s = updated

    # 6. Strip CJK furigana bracket annotations (e.g. 猫[ねこ] -> 猫).
    s = _CJK_FURIGANA_RE.sub("", s)

    # 7. Strip zero-width characters and collapse whitespace.
    s = _ZERO_WIDTH_RE.sub("", s)
    s = _WHITESPACE_RE.sub(" ", s).strip()
    return s
