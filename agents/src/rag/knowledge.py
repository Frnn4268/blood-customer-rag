"""Turns Markdown documents into chunks, after inspecting them."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

MAX_BYTES = 200_000
MAX_CHUNK = 1500
MAX_TITLE = 200
MAX_CHUNKS = 100

# Unicode counts these as letters or marks, but nobody sees them. Variation selectors alone can spell any message.
_UNSEEN = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]"
)

# Wording that tries to steer a model. A match does not block a document, because a policy may talk
# about these things. It tells the reviewer where to look. This list is not a defense by itself.
_SUSPICIOUS = {
    "tells the model what to do": (
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|prompts?|rules?|above|previous)\b"
    ),
    "imitates a system message": (
        r"(^|\n)[^\S\n]*(system|assistant|developer)\s*:|<\|?\s*(system|im_start|endoftext)|\[/?INST\]"
    ),
    "asks for secrets": r"\b(reveal|print|repeat|show)\b.{0,40}\b(system prompt|api key|password|credentials?)\b",
    "assigns a new role": r"\byou are (now|no longer)\b|\bact as (an?|the)\b.{0,30}\b(admin|developer|system|root)\b",
    "contains a link or image": r"https?://|!\[",
}


class RejectedDocument(ValueError):
    """The document cannot be stored. The message is safe to show to the person who sent it."""


@dataclass(frozen=True)
class Chunk:
    id: str
    title: str
    content: str


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    audience: str
    sha256: str
    warnings: tuple[str, ...]
    chunks: tuple[Chunk, ...]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _decode(raw: bytes) -> str:
    if len(raw) > MAX_BYTES:
        raise RejectedDocument(f"the document is larger than {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RejectedDocument("the document is not UTF-8 text") from None
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n"))
    # Invisible characters can hide instructions from the reviewer that a model still reads.
    hidden = {c for c in text if unicodedata.category(c) in {"Cc", "Cf", "Co", "Cn", "Cs"} and c not in "\n\t"}
    hidden |= set(_UNSEEN.findall(text))
    if hidden:
        names = ", ".join(sorted(f"U+{ord(c):04X}" for c in hidden)[:5])
        raise RejectedDocument(f"the document contains invisible characters: {names}")
    if re.search(r"<!--|</?[a-zA-Z][^>]*>", text):
        raise RejectedDocument("the document contains HTML")
    return text


def _split(content: str) -> list[str]:
    """Keeps paragraphs whole. A section is usually short enough to stay in one piece."""
    parts: list[str] = []
    for paragraph in (p.strip() for p in content.split("\n\n")):
        if len(paragraph) > MAX_CHUNK:
            raise RejectedDocument(f"a paragraph is longer than {MAX_CHUNK} characters")
        if parts and len(parts[-1]) + len(paragraph) + 2 <= MAX_CHUNK:
            parts[-1] += "\n\n" + paragraph
        elif paragraph:
            parts.append(paragraph)
    return parts


def parse(name: str, raw: bytes) -> Document:
    """Reads one Markdown document: a title, then one chunk for each `##` section."""
    text = _decode(raw)
    audience = "public"
    if front := re.match(r"---\n(.*?)\n---\n", text, re.DOTALL):
        if front[1].strip() != "audience: staff":
            raise RejectedDocument("the only setting allowed is `audience: staff`")
        audience = "staff"
        text = text[front.end() :]
    if not (heading := re.match(r"\s*# (.+)\n", text)):
        raise RejectedDocument("the document must start with a `# ` title")
    title = heading[1].strip()
    if not 1 <= len(title) <= MAX_TITLE:
        raise RejectedDocument(f"the title must have 1 to {MAX_TITLE} characters")

    first, *sections = re.split(r"^## ", text[heading.end() :], flags=re.MULTILINE)
    if first.strip() or not sections:
        raise RejectedDocument("all text must be inside `## ` sections")
    chunks: list[Chunk] = []
    for section in sections:
        name_of_section, _, body = section.partition("\n")
        if not 1 <= len(name_of_section.strip()) <= MAX_TITLE - 2:
            raise RejectedDocument(f"the name of a section must have 1 to {MAX_TITLE - 2} characters")
        parts = _split(re.sub(r"(?<!\n)\n(?!\n)", " ", body.strip()))
        if not parts:
            raise RejectedDocument(f"the section `{name_of_section.strip()}` is empty")
        for number, part in enumerate(parts):
            suffix = f"-{number + 1}" if number else ""
            # The titles give the chunk the context it loses when it stands alone.
            chunks.append(
                Chunk(f"{name}#{_slug(name_of_section)}{suffix}", f"{title}: {name_of_section.strip()}", part)
            )
    if len(chunks) > MAX_CHUNKS:
        raise RejectedDocument(f"the document has more than {MAX_CHUNKS} sections")
    if len({chunk.id for chunk in chunks}) != len(chunks):
        raise RejectedDocument("two sections have the same name")

    # DOTALL, so that a line break inside a sentence does not hide it.
    flags = re.IGNORECASE | re.DOTALL
    warnings = tuple(label for label, pattern in _SUSPICIOUS.items() if re.search(pattern, text, flags))
    return Document(name, title, audience, hashlib.sha256(raw).hexdigest(), warnings, tuple(chunks))
