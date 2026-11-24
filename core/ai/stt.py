"""Speech-to-text boundary. Audio is `needs_human` for now (policy decided in step 4)."""

from typing import Protocol


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes, mime_type: str) -> str | None: ...


class NullSpeechToText:
    """STT disabled: never transcribes, so audio goes to the manager."""

    def transcribe(self, audio: bytes, mime_type: str) -> str | None:
        return None
