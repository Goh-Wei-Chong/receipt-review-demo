# Receipt Review

[Try the interactive demo](https://goh-wei-chong.github.io/receipt-review-demo/) · No account required

Turn a receipt image into an expense entry. Compare the original photo with the raw OCR text, correct the extracted fields and export approved entries to CSV.

## Try it in a minute

1. Select **Run OCR** to scan the café receipt, then switch to **OCR text**. The first scan downloads the English recognition model.
2. Change `DEMO CAFE` to `Demo Cafe`. The original value stays visible under the edit.
3. Choose **Approve receipt**, then **View ledger** to see the corrected entry. Try another sample with the arrows, or choose a printed English receipt.
4. **Export CSV** downloads only approved rows. Open a second tab to see its independent, empty ledger.

## Design

- **Image preparation** checks JPEG and PNG signatures and dimensions, handles orientation and limits the longest side to 2,000 pixels. Each tab can hold up to six selected photos in addition to the fictional samples.
- **Recognition** uses a disposable Tesseract.js worker and an English LSTM model. The sample previews use precomputed OCR from the same images. Selecting a file or pressing Run OCR processes the actual pixels in the browser.
- **Extraction** uses text rules for merchant, transaction date, currency and total. For example, a bare dollar sign cannot establish which dollar currency was used. Uncertain fields can be left blank for review.
- **Review** keeps the prediction separate from edits, validates dates and amounts, groups totals by currency and protects CSV cells against spreadsheet formulas.
- **Isolation** is built into the static deployment. There is no account, database connection, receipt API, analytics script or persistent receipt store. The site serves its own static files, including OCR assets. Selected images, recognized text and edits stay in memory in the current tab. Reset or refresh to clear them. Downloaded CSV files remain on the device.

This is a standalone browser adaptation of the receipt review workflow. It uses a smaller set of extraction rules than the server application. The three fictional samples are functional examples, not an accuracy benchmark. Faint print, skew, handwriting and unusual layouts can lead to errors.

## Run locally

Serve the repository root with a static web server, for example `python3 -m http.server 8080 --bind 127.0.0.1`. Visit [localhost:8080](http://127.0.0.1:8080/). The submitted assets are ready to serve without installing dependencies.

For development, use Node.js 22 or newer.

```sh
npm ci --ignore-scripts
npm run vendor
node scripts/samples.mjs
npm test
```

The vendor script copies the pinned OCR assets and notices into [vendor](vendor/). The sample script regenerates the OCR text from three fictional PNGs in [assets](assets/). Only use fictional images in this public repository.

## Credits

[Tesseract.js](https://github.com/naptha/tesseract.js), the English model and dependency licenses are documented in [vendor/LICENSES.txt](vendor/LICENSES.txt). [DM Sans](assets/dm-sans-LICENSE.txt) and [Source Serif 4](assets/source-serif-4-LICENSE.txt) are bundled under the SIL Open Font License.
