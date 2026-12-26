from dataclasses import dataclass

from receipt_review.models import ExtractedReceipt


class ExtractionError(RuntimeError):
    """A provider could not produce a usable result; its message is safe for users."""


@dataclass(frozen=True)
class ExtractionResult:
    receipt: ExtractedReceipt
    model_id: str
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw_response: str | None = None
