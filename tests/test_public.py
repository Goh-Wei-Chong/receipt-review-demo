"""Exercise the real reader and verify isolation between visitors."""

from pathlib import Path

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from receipt_review.api import create_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "examples/sample-receipt.png").read_bytes()


def test_separate_ledgers_and_exports():
    with TestClient(create_app()) as first, TestClient(create_app()) as other:
        files = {"file": ("sample.png", SAMPLE, "image/png")}
        saved = first.post("/api/receipts", files=files)
        assert saved.status_code == 200
        entry = saved.json()
        path = "/api/receipts/" + entry["id"]
        assert entry["current"]["total_amount"] == "12.50"
        assert first.post("/api/receipts", files=files).json()["cached"]
        assert first.get(path + "/image").status_code == 200
        assert entry["id"] not in first.get("/api/exports/receipts.csv").text
        version = {"If-Match": first.get(path).headers["etag"]}
        edits = {**entry["current"], "merchant_name": "Test edit"}
        saved = first.patch(path, headers=version, json=edits)
        assert saved.status_code == 200
        assert first.post(path + "/approve", headers=version).status_code == 412
        version = {"If-Match": saved.headers["etag"]}
        assert first.post(path + "/approve", headers=version).status_code == 200
        assert "Test edit" in first.get("/api/exports/receipts.csv").text
        assert other.get("/api/receipts").json() == {"receipts": []}
        assert (
            other.get(path).status_code == other.get(path + "/image").status_code == 404
        )
        assert other.patch(path, headers=version, json=edits).status_code == 404
        assert len(other.get("/api/exports/receipts.csv").text.splitlines()) == 1


def test_bad_file_and_no_external_provider():
    with TestClient(create_app()) as api:
        assert (
            api.post(
                "/api/receipts", files={"file": ("invalid.png", b"invalid")}
            ).status_code
            == 422
        )
        assert api.get("/api/gemini/quota").status_code == 404
        assert api.post("/api/receipts/hybrid-preview").status_code in {404, 405}
        assert api.get("/api/receipts").json() == {"receipts": []}


def test_streamlit_flow():
    def visitor():
        return AppTest.from_file(
            str(ROOT / "streamlit_app.py"), default_timeout=60
        ).run()

    def click(app, label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception and not app.error

    owner = visitor()
    click(owner, "Try sample receipt")
    assert owner.text_input[0].value == "DEMO CAFE"
    owner.text_input[0].set_value("Reviewed Cafe")
    click(owner, "Save & approve")
    owner.radio(key="workspace").set_value("Ledger").run()
    click(owner, "Prepare CSV export")
    assert b"Reviewed Cafe" in owner.session_state["export_csv"]

    guest = visitor()
    guest.radio(key="workspace").set_value("Ledger").run()
    assert not guest.exception and not guest.error
    assert next(b for b in guest.button if b.label == "Prepare CSV export").disabled
    assert not guest.dataframe
    click(owner, "Prepare CSV export")
    assert b"Reviewed Cafe" in owner.session_state["export_csv"]
    assert "export_csv" not in guest.session_state
