"""Prepare agent replies for Slack's two message text formats."""

import re
from collections.abc import Iterator

# Standard Markdown is rendered by Slack via chat.postMessage.markdown_text.
# Slack only documents its <...> control syntax for mrkdwn, so send mixed
# replies through that path rather than risk rendering a mention as plain text.
_NATIVE = r"<(?:[@#!][^<>\n]+|(?:https?://|mailto:)[^<>\s]+\|[^<>\n]+)>"
_CODE = r"(?P<code>(?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`))"
_NATIVE_TOKEN = re.compile(_NATIVE)
_NATIVE_OR_CODE = re.compile(rf"{_CODE}|(?P<native>{_NATIVE})")
_INLINE = re.compile(
    rf"{_CODE}|(?P<native>{_NATIVE})"
    r"|\[(?P<label>[^\[\]\n]+)\]\((?P<url>(?:https?://|mailto:)[^\s()<>|]+)\)"
    r"|(?P<bold_marker>\*\*|__)(?=\S)(?P<bold>.+?)(?<=\S)(?P=bold_marker)"
    r"|~~(?=\S)(?P<strike>.+?)(?<=\S)~~"
)
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$", re.MULTILINE)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\n]*)(?:\n|$)", re.MULTILINE)


def _regions(text: str) -> Iterator[tuple[str, tuple[str, str] | None]]:
    """Yield prose and fenced blocks, reporting each fence's opening/closing markers."""
    start = 0
    opening: re.Match[str] | None = None
    for match in _FENCE.finditer(text):
        if opening is None:
            if match.start() > start:
                yield text[start : match.start()], None
            opening = match
        elif match[1][0] == opening[1][0] and len(match[1]) >= len(opening[1]) and not match[2].strip():
            yield text[opening.start() : match.end()], (opening[0].rstrip("\n"), opening[1])
            start = match.end()
            opening = None
    if opening is not None:
        yield text[opening.start() :], (opening[0].rstrip("\n"), opening[1])
    elif start < len(text):
        yield text[start:], None


def _mrkdwn_span(match: re.Match[str]) -> str:
    if match["code"] or match["native"]:
        return match[0]
    if match["url"]:
        return f"<{match['url']}|{match['label']}>"
    if match["bold"]:
        return f"*{match['bold']}*"
    return f"~{match['strike']}~"


def _mrkdwn(text: str) -> str:
    def heading(match: re.Match[str]) -> str:
        title = _INLINE.sub(_mrkdwn_span, match[1]).strip()
        return title if title.startswith("*") and title.endswith("*") else f"*{title}*"

    # Fenced and inline code are not prose. Slack's mrkdwn fences do not
    # take a language tag; keep the code, not the Markdown fence metadata.
    rendered = []
    for region, fence in _regions(text):
        if fence is None:
            start = 0
            for match in _HEADING.finditer(region):
                rendered.extend((_INLINE.sub(_mrkdwn_span, region[start : match.start()]), heading(match)))
                start = match.end()
            rendered.append(_INLINE.sub(_mrkdwn_span, region[start:]))
        else:
            opening, marker = fence
            lines = region[len(opening) :]
            closing = re.search(rf"(?m)^ {{0,3}}{marker[0]}{{{len(marker)},}}[^\S\n]*(?:\n|$)", lines)
            if closing:
                lines = lines[: closing.start()] + "```" + ("\n" if lines.endswith("\n") else "")
            rendered.append("```" + lines)
    return "".join(rendered)


def _cut(text: str, limit: int, *, preserve_native: bool = False) -> int:
    """Prefer a paragraph, line or word boundary without consuming whitespace."""
    end = limit
    for separator in ("\n\n", "\n", " ", "\t"):
        boundary = text.rfind(separator, limit // 2, limit)
        if boundary != -1:
            end = boundary + len(separator)
            break
    if preserve_native:
        start = text.rfind("<", 0, end)
        token = _NATIVE_TOKEN.match(text, start) if start > 0 else None
        if token is not None and token.end() > end:
            return start
    return end


def _split(text: str, limit: int, *, preserve_native: bool = False) -> Iterator[str]:
    chunk = ""
    for region, fence in _regions(text):
        if len(chunk) + len(region) <= limit:
            chunk += region
            continue
        if fence is None:
            while len(chunk) + len(region) > limit:
                if len(chunk) == limit:
                    yield chunk
                    chunk = ""
                    continue
                end = _cut(region, limit - len(chunk), preserve_native=preserve_native)
                if preserve_native and chunk and (token := _NATIVE_TOKEN.match(region)) and token.end() > end:
                    yield chunk
                    chunk = ""
                    continue
                yield chunk + region[:end]
                chunk, region = "", region[end:]
            chunk += region
            continue
        if chunk:
            yield chunk
        opening, marker = fence
        # A fence too large for one message closes and reopens across posts.
        # Shorter code blocks are kept whole rather than split to fill a post.
        opening += "\n"
        closing = "\n" + marker
        while len(region) > limit:
            end = _cut(region, limit - len(closing))
            if end <= len(opening):
                # An oversized opening line cannot be repeated within the limit.
                yield region[:limit]
                region = region[limit:]
                continue
            code = region[:end]
            yield code + (marker if code.endswith("\n") else closing)
            region = opening + region[end:]
        chunk = region
    if chunk:
        yield chunk


def reply_parts(text: str) -> tuple[bool, list[str]]:
    """Return whether to send standard Markdown and the bounded message bodies."""
    native = any(
        match["native"]
        for region, fence in _regions(text)
        if fence is None
        for match in _NATIVE_OR_CODE.finditer(region)
    )
    if native:
        return False, list(_split(_mrkdwn(text), 4_000, preserve_native=True))
    return True, list(_split(text, 12_000))
