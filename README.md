# Receipt Review

Turn a photo of a printed receipt into a checked expense entry. This branch runs the
Python version of Receipt Review with server-side OCR. The [browser version](https://goh-wei-chong.github.io/receipt-review-demo/)
processes images on your own device.

## Try it

1. Select **Try sample receipt** to read a fictional café receipt with PaddleOCR.
2. Compare the extracted fields with the image. Open **OCR details** to inspect the transcript and **Extraction record** to see the original prediction.
3. Edit the merchant name, then choose **Save & approve**.
4. In **Ledger**, select **Prepare CSV export** and download your approved entries.

Use fictional or non-sensitive images only. This version processes uploads on the
server. Each Streamlit session has its own temporary SQLite ledger in memory.
A refresh starts a new session. Download the CSV before leaving.
The app accepts up to six distinct receipts per session, with a 5 MiB limit per image.
Scanning runs one job at a time to limit server memory usage.

## How it works

- Streamlit calls a session-specific FastAPI app through HTTPX's in-process ASGI transport.
- Pillow validates and orients the image. RapidOCR runs PP-OCRv6 Small with ONNX Runtime on the CPU, using the model files bundled with the installed package.
- Python rules identify the merchant, date, currency and total. Ambiguous values can stay blank for review. Check the result against the receipt before approving.
- SQLAlchemy stores predictions separately from edits. Version checks prevent stale edits and the CSV export includes approved rows only.

This public edition has no external database, remote model calls or API keys.

## Run locally

Use Python 3.12 or 3.13 from the root of the `streamlit-public` branch.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

To run the OCR, isolation and export tests, install pytest and run `python -m pytest -q`.

## Deploy on Streamlit Community Cloud

Create a new app using branch `streamlit-public` and file `streamlit_app.py`.
Choose Python 3.12 or 3.13 and leave the secrets field empty.
