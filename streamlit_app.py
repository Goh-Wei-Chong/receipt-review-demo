"""Receipt Review — server OCR with an isolated ledger for each session."""

import asyncio
import html
import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import streamlit as st

from receipt_review.api import create_app

FIELD_LABELS = {
    "merchant_name": "Merchant",
    "transaction_date": "Date",
    "currency": "Currency",
    "total_amount": "Total amount",
}
FIELDS = tuple(FIELD_LABELS)
SAMPLE_RECEIPT = Path(__file__).resolve().parent / "examples" / "sample-receipt.png"

STYLES = Path(__file__).with_name("styles.css")


class APIError(RuntimeError):
    """A safe, user-facing error returned by the receipt service."""


class ReviewConflict(APIError):
    """The displayed version can no longer be saved safely."""


@st.cache_resource(
    scope="session", show_spinner=False, on_release=lambda api: api.state.store.close()
)
def _new_api(ledger_id: str):
    # Isolate independent state even when a test runner reuses a session ID.
    return create_app()


def _session_api():
    if "ledger_id" not in st.session_state:
        st.session_state["ledger_id"] = uuid4().hex
    return _new_api(st.session_state["ledger_id"])


async def _send(api, method, path, **kwargs):
    # This is a direct in-process ASGI call. The API has no public listener.
    transport = httpx.ASGITransport(app=api, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://receipt.local", trust_env=False
    ) as client:
        return await client.request(method, path, **kwargs)


def _error_detail(response: httpx.Response) -> str:
    """Turn both application and Pydantic errors into readable messages."""
    try:
        payload = response.json()
    except ValueError:
        return f"The receipt service returned an error ({response.status_code})."
    if not isinstance(payload, dict):
        return f"The receipt service returned an error ({response.status_code})."
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        messages = []
        for error in detail:
            if isinstance(error, dict):
                location = ".".join(
                    str(part) for part in error.get("loc", []) if part != "body"
                )
                message = str(error.get("msg", "Invalid value"))
                messages.append(f"{location}: {message}" if location else message)
            elif isinstance(error, str):
                messages.append(error)
        if messages:
            return " · ".join(messages)
    return f"The receipt service returned an error ({response.status_code})."


def _api_request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    response = asyncio.run(_send(_session_api(), method, path, **kwargs))
    if response.status_code == 412:
        raise ReviewConflict("This entry changed. Your draft has been kept.")
    if response.status_code == 428:
        raise ReviewConflict(
            "Reload this entry before saving. Your draft has been kept."
        )
    if not response.is_success:
        raise APIError(_error_detail(response))
    return response


def _api_json(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    response = _api_request(method, path, **kwargs)
    try:
        result = response.json()
    except ValueError as exc:
        raise APIError("The receipt service returned an unreadable response.") from exc
    if not isinstance(result, dict):
        raise APIError("The receipt service returned an unexpected response.")
    return result


def _clear_export() -> None:
    st.session_state.pop("export_csv", None)


def _activate(
    receipt_id: str, message: str | None = None, *, refresh: bool = False
) -> None:
    # Apply this at the start of the next run, before the selector is instantiated.
    st.session_state["pending_receipt_id"] = receipt_id
    st.session_state["pending_workspace"] = "Review"
    if refresh:
        st.session_state["refresh_receipt_id"] = receipt_id
    if message:
        st.session_state["flash_message"] = message
    st.rerun()


def _extract_upload(filename: str, content: bytes, mime_type: str) -> None:
    try:
        with st.spinner("Reading the receipt with PaddleOCR…"):
            receipt = _api_json(
                "POST", "/api/receipts", files={"file": (filename, content, mime_type)}
            )
        _clear_export()
        message = (
            "Opened the saved result for this image."
            if receipt.get("cached")
            else "Receipt ready for review."
        )
        receipt_id = str(receipt["id"])
        loaded = st.session_state.setdefault("receipt_snapshots", {}).get(receipt_id)
        if loaded is not None:
            if receipt.get("updated_at") != loaded.get("updated_at"):
                st.session_state.setdefault("receipt_conflicts", {})[receipt_id] = (
                    "This image has a newer saved entry. Your draft has been kept. "
                    "Load the latest saved entry to review those changes."
                )
            message = "Reopened your existing entry for this image. Unsaved edits have been kept."
        _activate(receipt_id, message)
    except APIError as exc:
        st.error(str(exc))


def _render_header(health: dict[str, Any] | None = None) -> str:
    with st.container(key="topbar", horizontal=True, vertical_alignment="center"):
        st.html('<div class="brand">Receipt Review</div>', width="content")
        if health is None:
            return ""
        section = st.radio(
            "Workspace",
            ["Add receipt", "Review", "Ledger"],
            horizontal=True,
            label_visibility="collapsed",
            key="workspace",
            width="stretch",
        )
        with st.popover(
            "Workspace",
            type="tertiary",
            icon=":material/lock:",
            key="workspace_info",
        ):
            st.markdown("**Temporary workspace**")
            st.write(
                "This server reads your photo with PP-OCRv6 Small. Only use non-sensitive examples."
            )
            st.caption(
                "Your session holds up to six receipts. Download approved entries before refreshing."
            )
            st.link_button(
                "View source on GitHub",
                "https://github.com/Goh-Wei-Chong/receipt-review-demo/tree/streamlit-public",
            )
    if not health.get("configured"):
        st.warning("The OCR reader is unavailable. Please try again later.")
    return str(section)


def _page_title(title: str, description: str) -> None:
    st.html(
        f'<div class="page-heading"><h1>{html.escape(title)}</h1>'
        f"<p>{html.escape(description)}</p></div>"
    )


def _render_setup_error(error: APIError) -> None:
    st.error(str(error))

    st.caption("Refresh to start a new session.")


def _source_label(mode):
    return "PaddleOCR"


def _apply_pending_state() -> None:
    if receipt_id := st.session_state.pop("refresh_receipt_id", None):
        st.session_state.setdefault("receipt_drafts", {}).pop(receipt_id, None)
        st.session_state.setdefault("receipt_conflicts", {}).pop(receipt_id, None)
        for field in FIELDS:
            st.session_state.pop(f"entry_{receipt_id}_{field}", None)
    if section := st.session_state.pop("pending_workspace", None):
        st.session_state["workspace"] = section


def _go_to(section: str) -> None:
    st.session_state["pending_workspace"] = section
    st.rerun()


def _waiting(receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in receipts if item.get("status") != "approved"]


def _singapore_time(timestamp: str) -> str:
    moment = datetime.fromisoformat(timestamp).astimezone(ZoneInfo("Asia/Singapore"))
    return moment.strftime("%d %b, %I:%M %p SGT").replace(", 0", ", ")


def _render_intake(health: dict[str, Any]) -> None:
    max_bytes = int(health.get("max_upload_bytes", 5 * 1024 * 1024))
    # Compact the drop area once a file is selected so the next action stays in view.
    has_file = bool(st.session_state.get("receipt_upload"))
    uploader = st.container(key="selected_photo" if has_file else "choose_photo")
    upload = uploader.file_uploader(
        "Receipt photo",
        key="receipt_upload",
        type=["jpg", "jpeg", "png", "webp"],
        max_upload_size=math.ceil(max_bytes / (1024 * 1024)),
        label_visibility="collapsed",
    )
    too_large = bool(upload and upload.size > max_bytes)
    if too_large:
        st.error(f"Choose an image smaller than {max_bytes / 1024 / 1024:g} MB.")
    not_configured = not health.get("configured", True)
    with st.container(
        horizontal=True, vertical_alignment="center", key="upload_actions"
    ):
        if st.button(
            "Extract receipt",
            type="primary",
            icon=":material/arrow_forward:",
            icon_position="right",
            disabled=upload is None or too_large or not_configured,
        ):
            assert upload is not None
            _extract_upload(
                upload.name,
                upload.getvalue(),
                upload.type or "application/octet-stream",
            )
        if not upload and st.button(
            "Try sample receipt",
            type="primary",
            help="Run the reader on a fictional receipt.",
            disabled=not_configured or not SAMPLE_RECEIPT.is_file(),
        ):
            try:
                _extract_upload(
                    SAMPLE_RECEIPT.name, SAMPLE_RECEIPT.read_bytes(), "image/png"
                )
            except OSError:
                st.error(
                    "The sample receipt could not be loaded. Upload a photo instead."
                )


def _render_queue(receipts: list[dict[str, Any]]) -> None:
    waiting = _waiting(receipts)
    if not waiting:
        if receipts:
            st.html("<h2>All caught up</h2><p>Export approved receipts in Ledger.</p>")
            if st.button("Open ledger"):
                _go_to("Ledger")
        else:
            st.html(
                '<h2>Your first receipt</h2><ol class="guide">'
                "<li><b>Upload one photo</b>Keep the store name and total in the frame.</li>"
                "<li><b>Check the details</b>Correct any mistakes beside the photo.</li>"
                "<li><b>Approve and export</b>Download approved receipts from Ledger.</li></ol>"
            )
        return
    st.html(f'<h2>Waiting for review <span class="count">{len(waiting)}</span></h2>')
    for position, receipt in enumerate(waiting[:4], start=1):
        receipt_id = str(receipt["id"])
        fields = receipt.get("current", {})
        merchant = (
            fields.get("merchant_name") or receipt.get("filename") or "Unknown merchant"
        )
        date = fields.get("transaction_date")
        try:
            date = datetime.fromisoformat(str(date)).strftime("%d %b %Y").lstrip("0")
        except ValueError:
            date = "Check date"
        amount = fields.get("total_amount")
        currency = fields.get("currency") or ""
        total = f"{currency} {amount}".strip() if amount is not None else "Check total"
        merchant = html.escape(str(merchant))

        method = "OCR"
        with st.container(
            horizontal=True,
            wrap=False,
            vertical_alignment="center",
            key=f"pending_{receipt_id}",
        ):
            st.html(
                f'<div class="queue-row"><div><b title="{merchant}">{merchant}</b>'
                f"<span>{date} · {method}</span></div><strong>{html.escape(total)}</strong></div>"
            )
            if st.button(
                f"Open receipt {position}",
                icon=":material/chevron_right:",
                icon_position="right",
                type="tertiary",
                key=f"review_{receipt_id}",
            ):
                _activate(receipt_id)
    if st.button(
        "View all receipts",
        type="tertiary",
        icon=":material/arrow_forward:",
        icon_position="right",
    ):
        _go_to("Ledger")


def _receipt_picker(receipts: list[dict[str, Any]]) -> str:
    # Keep the current receipt independent of the selector, which unmounts on other pages.
    lookup = {str(receipt["id"]): receipt for receipt in receipts}
    pending = st.session_state.pop("pending_receipt_id", None)
    selected = (
        pending
        or st.session_state.get("receipt_selection")
        or st.session_state.get("active_receipt_id")
    )
    if selected not in lookup:
        selected = str((_waiting(receipts) or receipts)[0]["id"])
    st.session_state["receipt_selection"] = selected

    def label(receipt_id: str) -> str:
        receipt = lookup[receipt_id]
        current = receipt.get("current", {})
        merchant = current.get("merchant_name") or receipt.get("filename", "Receipt")
        date = current.get("transaction_date") or "Check date"
        status = "Approved" if receipt.get("status") == "approved" else "To review"
        return f"{merchant}  ·  {date}  ·  {_source_label(receipt.get('mode'))}  ·  {status}"

    with st.container(horizontal=True, vertical_alignment="center", key="picker"):
        selected = str(
            st.selectbox(
                "Choose a receipt",
                options=list(lookup),
                format_func=label,
                label_visibility="collapsed",
                key="receipt_selection",
            )
        )
        st.session_state["active_receipt_id"] = selected
        ids = list(lookup)
        after = ids.index(selected) + 1
        upcoming = ids[after:] + ids[: after - 1]
        next_id = next(
            (i for i in upcoming if lookup[i].get("status") != "approved"), None
        )
        if next_id and st.button(
            "Next to review",
            key="next_review",
            icon=":material/arrow_forward:",
            icon_position="right",
        ):
            _activate(next_id)
    return selected


def _remember_field(receipt_id: str, field: str, widget_key: str) -> None:
    st.session_state.setdefault("receipt_drafts", {}).setdefault(receipt_id, {})[
        field
    ] = st.session_state[widget_key]


def _entry_input(
    receipt_id: str,
    field: str,
    label: str,
    current: dict[str, Any],
    **kwargs: Any,
) -> str:
    drafts = st.session_state.setdefault("receipt_drafts", {})
    draft = drafts.setdefault(
        receipt_id, {name: current.get(name) or "" for name in FIELDS}
    )
    widget_key = f"entry_{receipt_id}_{field}"
    if widget_key not in st.session_state:
        st.session_state[widget_key] = draft.get(field, current.get(field) or "")
    return str(
        st.text_input(
            label,
            key=widget_key,
            on_change=_remember_field,
            args=(receipt_id, field, widget_key),
            **kwargs,
        )
    )


def _render_provenance(receipt: dict[str, Any]) -> None:
    with st.expander("Extraction record"):
        st.caption(f"Source: {_source_label(receipt.get('mode'))}")
        st.caption("Original fields are retained separately from your corrections.")
        st.json(receipt.get("original", {}))
        version_label = "Rules" if receipt.get("mode") == "ocr" else "Prompt"
        st.caption(
            f"Model: {receipt.get('model_id', 'Unknown')} · "
            f"{version_label}: {receipt.get('prompt_version', 'Unknown')}"
        )
        latency = receipt.get("latency_ms")
        if isinstance(latency, (int, float)):
            st.caption(f"Processing time: {latency / 1000:.2f} seconds")
        st.caption(f"Reference: {receipt['id']}")


def _payload_from_inputs(values: dict[str, str]) -> dict[str, str | None]:
    payload: dict[str, str | None] = {
        field: values[field].strip() or None for field in FIELDS
    }
    if payload["currency"]:
        payload["currency"] = payload["currency"].upper()
    return payload


def _render_ocr_debugging(receipt: dict[str, Any], inputs: dict[str, str]) -> None:

    with st.expander("OCR details"):
        st.caption(
            "Compare what OCR read with the original extraction and your corrections. "
            "Opening this panel does not run extraction again."
        )
        text_column, fields_column = st.columns([1, 1.4], gap="large")
        with text_column:
            st.markdown("**Raw OCR text**")
            raw_text = receipt.get("raw_ocr_text")
            if raw_text and raw_text.startswith("=== Full receipt · "):
                st.caption(
                    "The selected page comes first. Labeled sections show the primary reading "
                    "and focused OCR retries when available. The original scan can still supply "
                    "a clearer total."
                )
            if raw_text is None:
                st.info("Raw OCR text was not saved for this receipt.")
            else:
                if not raw_text.strip():
                    st.info("OCR did not recognize any readable text in this receipt.")
                st.text_area(
                    "Raw OCR text",
                    value=raw_text,
                    height=360,
                    disabled=True,
                    key=f"raw_ocr_text_{receipt['id']}",
                    label_visibility="collapsed",
                )
        with fields_column:
            st.markdown("**Fields and corrections**")
            original = receipt.get("original", {})
            saved = receipt.get("current", {})
            draft = _payload_from_inputs(inputs)
            rows = []
            for field in FIELDS:
                changes = []
                if saved.get(field) != original.get(field):
                    changes.append("Saved correction")
                if draft[field] != saved.get(field):
                    changes.append("Unsaved edit")
                rows.append(
                    {
                        "Field": FIELD_LABELS[field],
                        "Original extraction": original.get(field) or "—",
                        "Saved value": saved.get(field) or "—",
                        "Current draft": draft[field] or "—",
                        "Status": " · ".join(changes) or "Unchanged",
                    }
                )
            st.dataframe(rows, width="stretch", hide_index=True)
            st.caption(
                "Current draft values are not saved until you choose Save corrections or "
                "Save & approve. Original extraction and raw OCR text remain unchanged."
            )
            st.caption(
                "The comparison trims surrounding spaces and uppercases currency, as on save."
            )


def _render_receipt(receipt_id: str) -> None:
    # Keep the reviewed fields and their version together across widget reruns.
    # Fetching a new version while retaining an old draft would bypass conflict checks.
    snapshots = st.session_state.setdefault("receipt_snapshots", {})
    conflicts = st.session_state.setdefault("receipt_conflicts", {})
    if receipt_id not in snapshots:
        try:
            snapshots[receipt_id] = _api_json("GET", f"/api/receipts/{receipt_id}")
        except APIError as exc:
            st.error(str(exc))
            return
    receipt = snapshots[receipt_id]
    approved = receipt.get("status") == "approved"
    filename = html.escape(str(receipt.get("filename", "Receipt")))
    source, entry = st.columns([1.12, 1], gap="large")
    with source:
        with st.container(key="document_board"):
            with st.container(horizontal=True, vertical_alignment="center", wrap=False):
                st.html(f'<div class="filename" title="{filename}">{filename}</div>')
                enlarged = st.toggle("Zoom in", key="enlarge_photo")
            try:
                with st.container(key="enlarged" if enlarged else "whole_photo"):
                    st.image(
                        _api_request(
                            "GET", f"/api/receipts/{receipt_id}/image"
                        ).content,
                        width="stretch",
                    )
            except APIError as exc:
                st.warning(str(exc))
    with entry:
        with st.container(key="review_sheet"):
            status = "Approved" if approved else "To review"
            color = "approved" if approved else "pending"
            st.html(
                f'<h2>Receipt details <span class="status {color}">{status}</span></h2>'
            )

            if receipt.get("mode") == "ocr":
                raw = receipt.get("raw_ocr_text")
                heading = (raw or "").partition("\n")[0]
                if raw is not None and (
                    not raw.strip() or heading.endswith(" · low confidence ===")
                ):
                    st.warning(
                        "OCR struggled to read this photo. Check each field or try a closer, "
                        "sharper photo with even lighting."
                    )
                elif (
                    heading.startswith("=== Full receipt · ")
                    and "· primary " not in heading
                ):
                    st.caption(
                        "OCR used an adjusted copy. Compare the readings under OCR details."
                    )

            for warning in receipt.get("warnings", []):
                # Missing fields are listed once below, from the current draft.
                if isinstance(warning, dict) and warning.get("code") == "missing_field":
                    continue
                message = (
                    warning.get("message")
                    if isinstance(warning, dict)
                    else str(warning)
                )
                if message:
                    st.warning(message)
            current = receipt.get("current", {})
            merchant = _entry_input(
                receipt_id,
                "merchant_name",
                "Merchant",
                current,
                placeholder="Name printed on the receipt",
            )
            transaction_date = _entry_input(
                receipt_id,
                "transaction_date",
                "Date",
                current,
                placeholder="YYYY-MM-DD",
                help="Use YYYY-MM-DD.",
            )
            left, right = st.columns([1, 1.6])
            with left:
                currency = _entry_input(
                    receipt_id,
                    "currency",
                    "Currency",
                    current,
                    placeholder="SGD",
                    max_chars=3,
                    help="Use a three-letter code such as SGD.",
                )
            with right:
                total_amount = _entry_input(
                    receipt_id,
                    "total_amount",
                    "Total amount",
                    current,
                    placeholder="0.00",
                    help="Final total, excluding cash tendered or change.",
                )
            inputs = {
                "merchant_name": merchant,
                "transaction_date": transaction_date,
                "currency": currency,
                "total_amount": total_amount,
            }
            missing = [
                FIELD_LABELS[field].lower()
                for field, value in inputs.items()
                if not value.strip()
            ]
            if missing:
                names = (
                    ", ".join(missing[:-1]) + " and " + missing[-1]
                    if len(missing) > 1
                    else missing[0]
                )
                st.caption(
                    f"Fill in the {names} to approve. You can save partial corrections now."
                )
            elif approved:
                st.caption(
                    "Approved for export. Saving corrections returns it to review."
                )
            else:
                st.caption(
                    "Save corrections to finish later. Approve to include this receipt in the CSV."
                )
            payload = _payload_from_inputs(inputs)
            changed = payload != {field: current.get(field) for field in FIELDS}
            save_column, approve_column = st.columns(2)
            save = save_column.button(
                "Save corrections",
                width="stretch",
                disabled=receipt_id in conflicts or (approved and not changed),
            )
            approve = approve_column.button(
                "Save & approve",
                type="primary",
                width="stretch",
                disabled=receipt_id in conflicts
                or bool(missing)
                or (approved and not changed),
            )
            if save or approve:
                try:
                    version = receipt.get("updated_at")
                    if not isinstance(version, str) or not version or '"' in version:
                        raise ReviewConflict(
                            "Reload this entry before saving. Your draft has been kept."
                        )
                    if changed:
                        saved = _api_json(
                            "PATCH",
                            f"/api/receipts/{receipt_id}",
                            json=payload,
                            headers={"If-Match": f'"{version}"'},
                        )
                        receipt = snapshots[receipt_id] = {**receipt, **saved}
                        _clear_export()
                    if approve:
                        version = receipt.get("updated_at")
                        if (
                            not isinstance(version, str)
                            or not version
                            or '"' in version
                        ):
                            raise ReviewConflict(
                                "Reload this entry before saving. Your draft has been kept."
                            )
                        approved_receipt = _api_json(
                            "POST",
                            f"/api/receipts/{receipt_id}/approve",
                            headers={"If-Match": f'"{version}"'},
                        )
                        snapshots[receipt_id] = {**receipt, **approved_receipt}
                        _clear_export()
                        _activate(
                            receipt_id,
                            "Entry approved. Download your CSV from Ledger.",
                            refresh=True,
                        )
                    elif changed:
                        _activate(
                            receipt_id,
                            "Corrections saved. The entry awaits approval.",
                            refresh=True,
                        )
                    else:
                        st.info("There are no changes to save.")
                except ReviewConflict as exc:
                    conflicts[receipt_id] = str(exc)
                    _clear_export()
                    st.rerun()
                except APIError as exc:
                    st.error(str(exc))
            if receipt_id in conflicts:
                st.warning(conflicts[receipt_id])
                reload_entry = st.button(
                    "Load latest saved entry", key=f"reload_{receipt_id}"
                )
                st.caption(
                    "Loading the latest saved entry replaces your unsaved edits."
                )
            else:
                with st.expander("Saved version"):
                    st.caption(
                        "Reloading replaces your unsaved edits with the last saved values."
                    )
                    reload_entry = st.button(
                        "Load latest saved entry", key=f"reload_{receipt_id}"
                    )
            if reload_entry:
                try:
                    latest = _api_json("GET", f"/api/receipts/{receipt_id}")
                except APIError as exc:
                    st.error(str(exc))
                else:
                    snapshots[receipt_id] = latest
                    _clear_export()
                    _activate(receipt_id, "Latest saved entry loaded.", refresh=True)
    _render_ocr_debugging(receipt, inputs)
    _render_provenance(receipt)


def _render_empty_state() -> None:
    _page_title(
        "Nothing to review yet",
        "Upload a receipt to check the details against the photo.",
    )
    if st.button("Add a receipt", type="primary"):
        _go_to("Add receipt")


def _open_selected_row(key: str, receipt_ids: list[str]) -> None:
    # Map the selection to the filtered rows that were displayed before this rerun.
    indices = st.session_state[key]["selection"]["rows"]
    if indices:
        st.session_state["pending_receipt_id"] = receipt_ids[indices[0]]
        st.session_state["pending_workspace"] = "Review"


def _render_history(receipts: list[dict[str, Any]]) -> None:
    count = len(receipts)
    waiting = len(_waiting(receipts))
    _page_title(
        "Ledger",
        f"{count} {'receipt' if count == 1 else 'receipts'}"
        f" · {waiting} to review · {count - waiting} approved",
    )
    filter_name = st.radio(
        "Show entries",
        ["All", "To review", "Approved"],
        horizontal=True,
        key="ledger_filter",
        label_visibility="collapsed",
    )
    visible = [
        receipt
        for receipt in receipts
        if filter_name == "All"
        or ((receipt.get("status") == "approved") == (filter_name == "Approved"))
    ]
    if not visible:
        st.caption(
            "No receipts match this filter."
            if receipts
            else "Add a receipt to start your ledger."
        )
    rows = []
    for receipt in visible:
        current = receipt.get("current", {})
        rows.append(
            {
                "Merchant": current.get("merchant_name") or "—",
                "Date": current.get("transaction_date") or "—",
                "Currency": current.get("currency") or "—",
                "Amount": current.get("total_amount") or "—",
                "Status": "Approved"
                if receipt.get("status") == "approved"
                else "To review",
                "Source": _source_label(receipt.get("mode")),
            }
        )
    if visible:
        key = f"ledger_{filter_name}"
        st.caption("Tick the box beside a receipt to review or edit it.")
        st.dataframe(
            rows,
            width="stretch",
            hide_index=True,
            selection_mode="single-row",
            row_height=44,
            key=key,
            on_select=partial(_open_selected_row, key, [str(r["id"]) for r in visible]),
        )
    totals: dict[str, Decimal] = {}
    for receipt in receipts:
        if receipt.get("status") != "approved":
            continue
        current = receipt.get("current", {})
        currency = current.get("currency")
        if not currency or not current.get("total_amount"):
            continue
        try:
            amount = Decimal(str(current["total_amount"]))
            if amount.is_finite():
                totals[str(currency)] = totals.get(str(currency), Decimal("0")) + amount
        except InvalidOperation:
            continue
    if totals:
        total_html = "".join(
            '<div class="ledger-total"><span>'
            + html.escape(currency)
            + "</span><strong>"
            + f"{amount:,.2f}"
            + "</strong></div>"
            for currency, amount in sorted(totals.items())
        )
        st.markdown(
            f'<div class="ledger-totals">{total_html}</div>', unsafe_allow_html=True
        )
        st.caption("Approved totals across all receipts, regardless of the filter.")


def _render_export(receipts: list[dict[str, Any]]) -> None:
    approved_count = sum(receipt.get("status") == "approved" for receipt in receipts)
    with st.container(key="export_tray"):
        copy, controls = st.columns([1.7, 1], vertical_alignment="center")
        with copy:
            st.html("<h2>Export approved receipts</h2>")
            st.caption(
                f"{approved_count} approved {'entry' if approved_count == 1 else 'entries'} · "
                "Includes all approved receipts, even those hidden by the filter."
            )
        with controls:
            if st.button(
                "Prepare CSV export", disabled=approved_count == 0, width="stretch"
            ):
                try:
                    st.session_state["export_csv"] = _api_request(
                        "GET", "/api/exports/receipts.csv"
                    ).content
                except APIError as exc:
                    st.error(str(exc))
            if "export_csv" in st.session_state:
                st.download_button(
                    "Download approved receipts",
                    data=st.session_state["export_csv"],
                    file_name="approved-receipts.csv",
                    mime="text/csv",
                    type="primary",
                    width="stretch",
                )


def main() -> None:
    st.set_page_config(page_title="Receipt Review", page_icon="🧾", layout="wide")
    st.html(STYLES)
    _apply_pending_state()
    try:
        health = _api_json("GET", "/health")
        receipts = _api_json("GET", "/api/receipts").get("receipts", [])
        if not isinstance(receipts, list):
            raise APIError("The receipt service returned an unexpected receipt list.")
    except APIError as exc:
        _render_header()
        _render_setup_error(exc)
        return
    section = _render_header(health)
    if message := st.session_state.pop("flash_message", None):
        st.success(message)
    if section == "Add receipt":
        with st.container(key="intake"):
            upload, queue = st.columns([1.45, 1], gap="large")
            with upload:
                _page_title(
                    "Add a receipt",
                    "Use the sample or a non-sensitive photo. This server processes uploads in a temporary session.",
                )
                _render_intake(health)
            with queue, st.container(key="sidebar"):
                with st.container(key="queue"):
                    _render_queue(receipts)
    elif section == "Ledger":
        _render_history(receipts)
        _render_export(receipts)
    elif receipts:
        _page_title(
            "Review receipt",
            "Check each field against the photo and correct any mistakes.",
        )
        _render_receipt(_receipt_picker(receipts))
    else:
        _render_empty_state()


if __name__ == "__main__":
    main()
