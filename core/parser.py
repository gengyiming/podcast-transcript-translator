import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class Paragraph:
    index: int
    speaker: Optional[str]
    text: str


# Matches timestamps in various formats:
# [00:01:23], (00:01:23), 00:01:23, [01:23], (01:23), 01:23
# With optional fractional seconds like .500
TIMESTAMP_RE = re.compile(
    r'[\[\(]?'
    r'(?:\d{1,2}:)?\d{1,2}:\d{2}'
    r'(?:[.,]\d+)?'
    r'[\]\)]?'
)

# Speaker pattern: "Name:" at start of line (after timestamp removal)
# Supports names like "John Smith", "Dr. Jane", "Host", "Speaker 1", "J.D. Vance"
SPEAKER_RE = re.compile(r'^([A-Z][A-Za-z0-9\s.\-\']+?)\s*:\s*')


def _has_timestamp(line: str) -> bool:
    return bool(TIMESTAMP_RE.search(line))


def _remove_timestamps(line: str) -> str:
    """Remove all timestamp patterns from a line."""
    cleaned = TIMESTAMP_RE.sub('', line).strip()
    # Remove leftover separators like " - " or " | " that might follow timestamps
    cleaned = re.sub(r'^[\s\-|:]+', '', cleaned).strip()
    return cleaned


def parse_transcript(content: str) -> list[Paragraph]:
    """Parse a podcast transcript into paragraphs, removing timestamps and preserving speakers."""
    lines = content.splitlines()
    paragraphs: list[Paragraph] = []
    current_speaker: Optional[str] = None
    current_text_lines: list[str] = []
    index = 0

    def flush():
        nonlocal index, current_speaker, current_text_lines
        if current_text_lines:
            text = ' '.join(current_text_lines).strip()
            if text:
                paragraphs.append(Paragraph(
                    index=index,
                    speaker=current_speaker,
                    text=text,
                ))
                index += 1
            current_text_lines = []

    for line in lines:
        stripped = line.strip()

        # Blank line: finalize current paragraph
        if not stripped:
            flush()
            current_speaker = None
            continue

        # Remove timestamps
        cleaned = _remove_timestamps(stripped) if _has_timestamp(stripped) else stripped

        # Skip lines that were only timestamps
        if not cleaned:
            continue

        # Check for speaker label
        speaker_match = SPEAKER_RE.match(cleaned)
        if speaker_match:
            candidate = speaker_match.group(1).strip()
            # Heuristic: speaker names are typically short (< 40 chars)
            if len(candidate) < 40:
                # New speaker = new paragraph
                flush()
                current_speaker = candidate
                remainder = cleaned[speaker_match.end():].strip()
                if remainder:
                    current_text_lines.append(remainder)
                continue

        # If this line had a timestamp and we already have text, it's a new segment
        if _has_timestamp(stripped) and current_text_lines:
            flush()
            # Don't reset speaker - could be same speaker continuing
            current_text_lines.append(cleaned)
        else:
            # Continuation line
            current_text_lines.append(cleaned)

    # Flush remaining
    flush()

    return paragraphs
