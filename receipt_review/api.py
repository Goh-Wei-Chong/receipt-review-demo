"""HTTP API for receipt extraction and human review."""

import csv
import hashlib
import io
import re
import threading
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from receipt_review.extraction import ExtractionError
from receipt_review.images import ImageValidationError, PreparedImage, prepare_image
from receipt_review.models import (
    ExtractedReceipt,
    ReceiptCorrection,
    ValidationWarning,
    validate_receipt,
)
from receipt_review.paddle_ocr import PaddleExtractor
from receipt_review.storage import ReceiptStore, StorageError, utc_now

REVIEW_PRECONDITION_SCHEMA = {
    "parameters": [
        {
            "name": "If-Match",
            "in": "header",
            "required": True,
            "description": (
                "One strong ETag from the receipt's latest detail or save response. "
                "Send the updated_at value inside double quotes."
            ),
            "schema": {"type": "string"},
        }
    ],
    "responses": {
        "400": {"description": "Malformed review version header."},
        "412": {"description": "The entry changed; reload before saving or approving."},
        "428": {"description": "The review version header is required."},
    },
}


class ReceiptResponse(BaseModel):
    id: str
    filename: str
    status: str
    mode: str
    created_at: str
    updated_at: str
    original: ExtractedReceipt
    current: ExtractedReceipt
    warnings: list[ValidationWarning]
    model_id: str
    prompt_version: str
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    cached: bool = False
    image_url: str


class ReceiptDetailResponse(ReceiptResponse):
    raw_ocr_text: str | None = None


def public_receipt(row: dict[str, Any], *, cached: bool = False) -> ReceiptResponse:
    return ReceiptResponse.model_validate(
        {**row, "cached": cached, "image_url": f"/api/receipts/{row['id']}/image"}
    )


def spreadsheet_safe(value: Any) -> str:
    """Keep text from being interpreted as a spreadsheet formula on CSV import."""
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + text
    return text


# Bound peak memory across visitors. No receipt data is shared.
_SCAN_SLOT = threading.Lock()
MAX_UPLOAD = 5 * 1024 * 1024
MAX_RECEIPTS = 6


def create_app() -> FastAPI:
    store = ReceiptStore()
    provider = PaddleExtractor()
    app = FastAPI(
        title="Receipt Review", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.store = store

    @app.exception_handler(StorageError)
    async def storage_unavailable(request: Request, error: StorageError):
        return JSONResponse(status_code=503, content={"detail": str(error)})

    def provider_status() -> tuple[bool, str, str | None]:
        try:
            provider.check_ready()
            return True, provider.model_id, None
        except ExtractionError as exc:
            return False, "not configured", str(exc)

    def require_receipt(receipt_id: str) -> dict[str, Any]:
        row = store.get(receipt_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Receipt not found.")
        return row

    def review_version(request: Request) -> str:
        values = request.headers.getlist("if-match")
        if not values:
            raise HTTPException(
                status_code=428,
                detail=(
                    "Reload this entry before saving or approving; its review version is required."
                ),
            )
        match = (
            re.fullmatch(r'"([\x21\x23-\x5b\x5d-\x7e]{1,128})"', values[0].strip())
            if len(values) == 1
            else None
        )
        if match is None:
            raise HTTPException(
                status_code=400,
                detail="Use one quoted receipt version in If-Match.",
            )
        return match.group(1)

    def stale_review() -> HTTPException:
        return HTTPException(
            status_code=412,
            detail=(
                "This entry changed in another tab or session. "
                "Reload the latest entry before saving or approving."
            ),
        )

    def set_review_etag(response: Response, row: dict[str, Any]) -> None:
        response.headers["ETag"] = f'"{row["updated_at"]}"'

    @app.get("/health")
    def health() -> dict[str, Any]:
        configured, model_id, configuration_error = provider_status()

        return {
            "status": "ok",
            "mode": "ocr",
            "configured": configured,
            "model_id": model_id,
            "configuration_error": configuration_error,
            "max_upload_bytes": MAX_UPLOAD,
        }

    def read_upload(file: UploadFile) -> tuple[bytes, PreparedImage]:
        try:
            raw = file.file.read(MAX_UPLOAD + 1)
        finally:
            file.file.close()
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(
                status_code=413, detail="Image exceeds the upload size limit."
            )
        try:
            image = prepare_image(raw, max_bytes=MAX_UPLOAD)
        except ImageValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return raw, image

    @app.post("/api/receipts", response_model=ReceiptResponse)
    def upload_receipt(file: Annotated[UploadFile, File()]) -> ReceiptResponse:
        if not _SCAN_SLOT.acquire(blocking=False):
            raise HTTPException(
                429, "Another scan is in progress. Try again in a few seconds."
            )
        try:
            raw, image = read_upload(file)
            fingerprint = hashlib.sha256(raw).hexdigest()
            existing = store.find_by_fingerprint(fingerprint)
            if existing is not None:
                return public_receipt(existing, cached=True)
            if len(store.list()) >= MAX_RECEIPTS:
                raise HTTPException(
                    429, "Six receipts per session. Export and refresh to start again."
                )
            started = perf_counter()
            try:
                result = provider.extract(image)
            except ExtractionError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            latency_ms = round((perf_counter() - started) * 1000)
            original = result.receipt.model_dump(mode="json")
            warnings = [item.model_dump() for item in validate_receipt(result.receipt)]
            receipt_id = uuid4().hex
            now = utc_now()
            row = store.insert(
                {
                    "id": receipt_id,
                    "fingerprint": fingerprint,
                    "filename": Path(file.filename or "receipt").name[:255],
                    "image_path": "",
                    "status": "needs_review",
                    "mode": provider.mode,
                    "original": original,
                    "raw_response": result.raw_response,
                    "current": dict(original),
                    "warnings": warnings,
                    "model_id": result.model_id,
                    "prompt_version": result.prompt_version,
                    "latency_ms": latency_ms,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "created_at": now,
                    "updated_at": now,
                },
                image_content=image.content,
                mime_type=image.mime_type,
            )

        finally:
            _SCAN_SLOT.release()
        return public_receipt(row)

    @app.get("/api/receipts", response_model=dict[str, list[ReceiptResponse]])
    def list_receipts() -> dict[str, list[ReceiptResponse]]:
        return {"receipts": [public_receipt(row) for row in store.list()]}

    @app.get("/api/receipts/{receipt_id}", response_model=ReceiptDetailResponse)
    def get_receipt(receipt_id: str, response: Response) -> ReceiptDetailResponse:
        row = require_receipt(receipt_id)
        response.headers["Cache-Control"] = "private, no-store"
        set_review_etag(response, row)
        return ReceiptDetailResponse(
            **public_receipt(row).model_dump(),
            raw_ocr_text=row["raw_response"],
        )

    @app.get("/api/receipts/{receipt_id}/image")
    def get_image(receipt_id: str) -> Response:
        require_receipt(receipt_id)
        image = store.get_image(receipt_id)
        if image is None:
            raise HTTPException(
                status_code=404, detail="Receipt image is no longer available."
            )
        content, mime_type = image
        return Response(
            content,
            media_type=mime_type,
            headers={"Cache-Control": "private, no-store"},
        )

    @app.patch(
        "/api/receipts/{receipt_id}",
        response_model=ReceiptResponse,
        openapi_extra=REVIEW_PRECONDITION_SCHEMA,
    )
    def correct_receipt(
        receipt_id: str,
        correction: ReceiptCorrection,
        request: Request,
        response: Response,
    ) -> ReceiptResponse:
        existing = require_receipt(receipt_id)
        expected_updated_at = review_version(request)
        if existing["updated_at"] != expected_updated_at:
            raise stale_review()
        current = ExtractedReceipt.model_validate(correction.model_dump())
        row = store.update(
            receipt_id,
            expected_updated_at=expected_updated_at,
            current=current.model_dump(mode="json"),
            warnings=[item.model_dump() for item in validate_receipt(current)],
            status="needs_review",
        )
        if row is None:
            require_receipt(receipt_id)
            raise stale_review()
        set_review_etag(response, row)
        return public_receipt(row)

    @app.post(
        "/api/receipts/{receipt_id}/approve",
        response_model=ReceiptResponse,
        openapi_extra=REVIEW_PRECONDITION_SCHEMA,
    )
    def approve_receipt(
        receipt_id: str, request: Request, response: Response
    ) -> ReceiptResponse:
        row = require_receipt(receipt_id)
        expected_updated_at = review_version(request)
        if row["updated_at"] != expected_updated_at:
            raise stale_review()
        current = ExtractedReceipt.model_validate(row["current"])
        warnings = validate_receipt(current)
        if warnings:
            raise HTTPException(
                status_code=422,
                detail="Resolve the review warnings before approval: "
                + " ".join(item.message for item in warnings),
            )
        updated = store.update(
            receipt_id,
            expected_updated_at=expected_updated_at,
            current=row["current"],
            warnings=[],
            status="approved",
        )
        if updated is None:
            require_receipt(receipt_id)
            raise stale_review()
        set_review_etag(response, updated)
        return public_receipt(updated)

    @app.get("/api/exports/receipts.csv")
    def export_receipts() -> Response:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        fields = ["merchant_name", "transaction_date", "currency", "total_amount"]
        writer.writerow(["receipt_id", *fields, "extraction_mode"])
        for row in store.list(approved_only=True):
            writer.writerow(
                [
                    row["id"],
                    *[spreadsheet_safe(row["current"].get(key)) for key in fields],
                    row["mode"],
                ]
            )
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="approved-receipts.csv"'
            },
        )

    return app
