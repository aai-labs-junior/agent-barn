"""Build Slack Block Kit messages from Agent replies at the provider boundary."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

# https://docs.slack.dev/reference/block-kit/blocks/markdown-block
_MARKDOWN_LIMIT = 12_000
_SECTION_LIMIT = 3_000
_BLOCK_LIMIT = 50
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\n]*)")
_NATIVE = r"<(?:[@#][A-Z0-9]+(?:\|[^<>\n]*)?|![^<>\s|]+(?:\|[^<>\n]*)?|(?:https?://|mailto:)[^<>\s|]+\|[^<>\n]*)>"
_PROTECTED = r"\\[^\n]|(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)"
_NATIVE_INLINE = re.compile(rf"{_PROTECTED}|(?P<native>{_NATIVE})")
_INLINE = re.compile(
    rf"{_PROTECTED}|{_NATIVE}"
    r"|\[(?P<label>[^\[\]\n]+)\]\((?P<url>https?://[^\s<>|)]+)\)"
    r"|\*\*(?P<bold>[^*\n]+)\*\*|__(?P<underscore>[^_\n]+)__"
    r"|~~(?P<strike>[^~\n]+)~~",
)
_NATIVE_TOKEN = re.compile(_NATIVE)
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?(?=\s*$)")


@dataclass(frozen=True)
class _Block:
    source: str
    text: str
    kind: str = "markdown"

    def payload(self) -> dict:
        if self.kind == "markdown":
            return {"type": "markdown", "text": self.text}
        return {"type": "section", "text": {"type": "mrkdwn", "text": self.text, "verbatim": True}}


def _mrkdwn_inline(match: re.Match[str]) -> str:
    if match["url"]:
        return f"<{match['url']}|{match['label']}>"
    if bold := match["bold"] or match["underscore"]:
        return f"*{bold}*"
    if strike := match["strike"]:
        return f"~{strike}~"
    return match[0]


def _cut(text: str, limit: int) -> int:
    """Prefer a paragraph or line break without dropping any whitespace."""
    if len(text) <= limit:
        return len(text)
    for separator in ("\n\n", "\n", " "):
        if (index := text.rfind(separator, limit // 2, limit)) >= 0:
            return index + len(separator)
    return limit


def _bounded(text: str, limit: int, *, native: bool = False) -> Iterator[str]:
    spans = (m for m in _NATIVE_TOKEN.finditer(text) if m.end() - m.start() <= limit) if native else iter(())
    token = next(spans, None)
    start = 0
    while start < len(text):
        end = start + _cut(text[start:], limit)
        while token and token.end() <= end:
            token = next(spans, None)
        if token and start < token.start() < end < token.end():
            end = token.start()
        yield text[start:end]
        start = end


def _fenced(source: str, opening: str, closing: str, marker: str) -> Iterator[_Block]:
    if len(source) <= _MARKDOWN_LIMIT:
        yield _Block(source, source)
        return

    # Repeat the fence when a single code block exceeds Slack's limit. Keep
    # the untouched source separately for notifications/accessibility text.
    # A pathological fence/info string must not consume all the chunk space.
    body = source[len(opening) : len(source) - len(closing)]
    if len(opening) > 200 or len(closing) > 200:
        for chunk in _bounded(source, _MARKDOWN_LIMIT - 8):
            yield _Block(chunk, f"```\n{chunk}\n```")
        return

    chunks = list(_bounded(body, _MARKDOWN_LIMIT - len(opening) - len(marker) - 2))
    for index, chunk in enumerate(chunks):
        raw = (opening if index == 0 else "") + chunk + (closing if index == len(chunks) - 1 else "")
        body_end = chunk if chunk.endswith("\n") else chunk + "\n"
        yield _Block(raw, f"{opening}{body_end}{marker}\n")


def _reply_blocks(text: str) -> Iterator[_Block]:
    pending = []
    fenced = []
    marker = ""
    for line in text.splitlines(keepends=True):
        fence = _FENCE.match(line)
        if marker:
            fenced.append(line)
            if fence and fence[1].startswith(marker) and not fence[2].strip():
                yield from _fenced("".join(fenced), fenced[0], line, marker)
                fenced.clear()
                marker = ""
            continue
        if fence and (fence[1][0] == "~" or "`" not in fence[2]):
            yield from (_Block(chunk, chunk) for chunk in _bounded("".join(pending), _MARKDOWN_LIMIT))
            pending.clear()
            marker = fence[1]
            fenced.append(line)
        elif _NATIVE_TOKEN.search(line) and any(match["native"] for match in _NATIVE_INLINE.finditer(line)):
            # Slack documents manual mention parsing for mrkdwn text objects,
            # not for Markdown blocks. Keep that line together so the reference
            # appears in context instead of on a separate line.
            yield from (_Block(chunk, chunk) for chunk in _bounded("".join(pending), _MARKDOWN_LIMIT))
            pending.clear()
            for chunk in _bounded(line, _SECTION_LIMIT, native=True):
                formatted = _INLINE.sub(_mrkdwn_inline, chunk)
                formatted = _HEADING.sub(r"*\1*", formatted)
                yield _Block(chunk, formatted, "section")
        else:
            pending.append(line)
    if fenced:
        yield from _fenced("".join(fenced), fenced[0], "", marker)
    else:
        yield from (_Block(chunk, chunk) for chunk in _bounded("".join(pending), _MARKDOWN_LIMIT))


def reply_messages(text: str) -> Iterator[tuple[str, list[dict]]]:
    # The normal case is passed unmodified to Slack's Markdown renderer, so
    # tables, lists, and code retain their Markdown context.
    if len(text) <= _MARKDOWN_LIMIT and not _NATIVE_TOKEN.search(text):
        yield text, [_Block(text, text).payload()]
        return

    blocks: list[dict] = []
    source: list[str] = []
    size = 0
    for block in _reply_blocks(text):
        if blocks and (size + len(block.text) > _MARKDOWN_LIMIT or len(blocks) >= _BLOCK_LIMIT):
            yield "".join(source), blocks
            blocks, source, size = [], [], 0
        blocks.append(block.payload())
        source.append(block.source)
        size += len(block.text)
    if blocks:
        yield "".join(source), blocks
