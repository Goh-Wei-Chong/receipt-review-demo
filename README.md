# Receipt Review — Browser demo

[Try the OCR demo](https://goh-wei-chong.github.io/receipt-review-demo/) ·
[See the hybrid results](#paddleocr-and-gemini-comparison) ·
[Browser benchmarks](#ocr-evaluation-on-real-receipts)

Turn a receipt photo into an expense entry. Check the OCR text against the photo,
correct the fields and export approved entries to CSV. **This demo runs in your
browser** with PaddleOCR and JavaScript rules. It needs no account and makes no
Gemini requests.

I also built a private version that pairs **PaddleOCR with Gemini 3.1 Flash-Lite**.
On eight real receipts, the hybrid matched Gemini's image results using **61.4%
fewer prompt tokens**. The comparison below covers that separate experiment.

## Try it in a minute

1. Select **Run OCR** to scan the café receipt, then switch to **OCR text**. The first scan loads about 54 MB of PaddleOCR files before compression. Browsing the sample previews needs no OCR downloads.
2. Change `DEMO CAFE` to `Demo Cafe`. The original value stays visible under the edit.
3. Choose **Approve receipt**, then **View ledger** to see the corrected entry. Try another sample with the arrows, or choose a printed English receipt.
4. **Export CSV** downloads only approved rows. Open a second tab to see its independent, empty ledger.

## PaddleOCR and Gemini comparison

All three totals my Python rules missed were already in the OCR text. The rules
picked the wrong amount once and left two totals blank. Could Gemini find the
right numbers without seeing the photo?

I tested all three approaches on the **same eight real [SROIE scans](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE)**
from four merchants. A complete match means the merchant, date and total all
matched the published labels on a single receipt. Currency was unlabelled.

| Method | Merchant | Date | Total | Complete matches | Median time | Prompt tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PaddleOCR + Python rules | 6/8 | 8/8 | 5/8 | 4/8 | 1.09 s | — |
| Gemini reading the image | 7/8 | 8/8 | 8/8 | 7/8 | 2.93 s | 10,116 |
| **PaddleOCR text + Gemini** | **7/8** | **8/8** | **8/8** | **7/8** | **2.03 s** | **3,909** |

Gemini recovered all three missed totals from the transcript. Both Gemini
methods matched the same **23 of 24 fields**. The remaining difference was a
misspelling in a published merchant name. I kept the original label when scoring.

I made the hybrid optional in the private app. PaddleOCR reads the photo first.
The user can remove sensitive information and explicitly submit the remaining
text to Gemini. OCR alone is still the default.

<details>
<summary>How I measured the results and what the sample can tell us</summary>

I selected eight public scans after a privacy review, before comparing extraction
results. The zero-based SROIE test rows were 153, 246, 248, 256, 265, 282, 336
and 341 at revision `bffe40c26759f3376ec2b3ae9031dbba54cd587c`. Both text
methods used the same unedited PP-OCRv6 Small transcripts. Both Gemini methods
used the same instructions, JSON schema and day-first date policy.

Prompt tokens are totals across eight successful responses per Gemini method.
Median times include OCR where used and exclude a timed-out image request.
The slowest successful hybrid run took 9.71 seconds. This small sample cannot
predict performance on other merchants or phone photos. The browser's separate
16-scan evaluation appears [below](#ocr-evaluation-on-real-receipts).

</details>

## Design

- **Image preparation** checks JPEG, PNG and still WebP signatures and dimensions, rejects animated WebP, handles orientation and limits the longest side to 2,000 pixels. Each tab can hold up to six selected photos in addition to the fictional samples.
- **Recognition** uses the pretrained PP-OCRv6 Small text detector and recognizer. A dedicated worker runs PaddleOCR.js with OpenCV.js and ONNX Runtime Web on the device. The detector locates text boxes, the recognizer reads them and the app groups boxes into rows to keep labels next to their amounts. The sample previews use saved results from these same models.
- **Photo recovery** checks text alignment and contrast on a thumbnail. The app straightens text on a temporary copy, tries the opposite rotation for weak sideways readings and can adjust shadow or grain when a scan is unclear. It compares complete readings using confidence, text coverage and price patterns. A failed retry leaves the best completed reading available.
- **Fallback** runs Tesseract.js locally if PaddleOCR cannot load, fails during recognition or returns no text. The review form identifies the engine used. All attempts share a 60-second limit, including the first download. The browser can cache static model files under its usual HTTP cache rules.
- **Extraction** uses text rules for merchant, transaction date, currency and total. For example, a bare dollar sign cannot establish which dollar currency was used. Uncertain fields can be left blank for review.
- **Review** keeps the prediction separate from edits, validates dates and amounts, groups totals by currency and protects CSV cells against spreadsheet formulas.
- **Isolation** is built into the static deployment. There is no account, database connection, receipt API, analytics script or persistent receipt store. The site serves its own static files, including OCR assets. Selected images, recognized text and edits stay in memory in the current tab. Reset or refresh to clear them. Downloaded CSV files remain on the device.

This standalone browser adaptation uses a smaller set of extraction rules than the server application. The three fictional samples demonstrate the workflow. Faint print, skew, handwriting and unusual layouts can lead to errors.

## OCR evaluation on real receipts

I used original [SROIE receipt scans](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) and their published annotations. The app prepared each input as it would for an upload. There were no synthetic receipts or simulated camera defects in this comparison.

### 2026-12-23 · Moving from Tesseract.js to PaddleOCR

The browser now tries PP-OCRv6 Small first and reports when it uses the Tesseract.js fallback. The model runs locally with PaddleOCR.js 0.4.2 and ONNX Runtime Web 1.24.3. I kept the fallback for devices that cannot initialize the larger model. No OCR API key or per-scan payment is required.

### Held-out results

For the first comparison, I froze the recognition and extraction code before testing both engines on 20 test-split receipts (seed `20261232`). Four exceeded the demo's 25-megapixel limit, leaving the same 16 accepted images for both engines. No scans were excluded based on OCR output.

| Engine | Raw token F1 / 100 | Merchant | Date | Total | All three |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tesseract.js 7.0.0 with automatic retries | 65.53 | 3/16 | 5/16 | 4/16 | 1/16 |
| PP-OCRv6 Small with photo recovery | **91.21** | **5/16** | **8/16** | **8/16** | 1/16 |

PaddleOCR had higher token F1 on all 16 receipts. That improvement came with a speed trade-off. Median time per scan went from 0.88 to 3.13 seconds in local Node.js runs with the models already loaded. Browser and device speeds will vary.

After the first comparison, I checked separate real phone photos offline. Two were WebP. I added support for still WebP, aligned prices using the tilt of detected text, and used nearby weekdays and independent payment amounts to resolve some ambiguities. A printed website can corroborate an existing merchant header. Rerunning the same 16 scans gave the same aggregate scores. This rerun is a regression check on a known set. The phone photos and their contents stay outside this repository.

**The field parser still needs work.** With PaddleOCR it left seven dates and seven totals blank and returned one incorrect value for each. Only one receipt had all three fields correct. Ambiguous dates and disputed totals stay blank for review.

Token F1 measures overlap between recognized and annotated words and numbers, including repetitions. It ignores case and word order, then averages one score per receipt. Field counts use the same parser for both engines. Merchant names must match after case and whitespace normalization, dates must match exactly, and amounts must be numerically equal. Blanks count as misses. SROIE does not label currency.

### Development comparisons

On the training split (seed `42`), two of 20 scans exceeded the same limit. I used the other 18 for model selection. Every row starts from those original images. Preprocessing in the table describes a step in the OCR pipeline.

| Development approach | Mean token F1 / 100 |
| --- | ---: |
| Tesseract, single block (PSM 6) | 72.89 |
| Tesseract, single column (PSM 4) | 69.73 |
| Tesseract, grayscale and automatic contrast | 65.04 |
| Tesseract, local lighting normalization | 70.91 |
| Tesseract, selective rotation and lighting retries | 73.32 |
| Tesseract, smoothing upright scans below 60 confidence | 75.76 |
| Tesseract, automatic retries including smoothing below 70 confidence | 77.11 |
| PP-OCRv6 Tiny, single scan | 84.42 |
| PP-OCRv6 Small, single scan | 90.27 |
| PP-OCRv6 Small, photo recovery | **90.32** |

These small samples cannot establish accuracy on other shops, languages or phone photos. The scores use the dataset's labels without a separate human audit.

### Reproduce the two shipped engines

From this repository, use Python 3.9+ and Node.js 22+. The [downloader](scripts/fetch-sroie.py) uses the Python standard library to fetch the 20 public test scans and annotations to a temporary directory outside the repository. It checks the Hugging Face Dataset Viewer revision `bffe40c26759f3376ec2b3ae9031dbba54cd587c` and a SHA-256 digest of the scans, labels and transcripts. It reads the dataset dates day-first.

```sh
DATA="$(mktemp -d /tmp/receipt-review.XXXXXXXX)/sroie"
python3 scripts/fetch-sroie.py "$DATA"
npm ci --ignore-scripts
npm install --no-save --package-lock=false --ignore-scripts @napi-rs/canvas@1.2.1
node scripts/evaluate.mjs "$DATA" "$DATA/refs.json"
```

The [comparison script](scripts/evaluate.mjs) runs the bundled models locally, applies the demo's upload limits and prints aggregate scores. Node canvas and worker adapters approximate browser rendering and reuse initialized models. The comparison does not upload images or save OCR predictions.

## Run locally

Serve a copy of the tracked files to keep private test photos and other local files outside the web root. The committed assets are ready to use without installing dependencies.

```sh
SITE=$(mktemp -d)
git archive HEAD | tar -x -C "$SITE"
python3 -m http.server 8080 --bind 127.0.0.1 --directory "$SITE"
```

Visit [localhost:8080](http://127.0.0.1:8080/).

For development, use Node.js 22 or newer.

```sh
npm ci --ignore-scripts
npm run vendor
(cd vendor/paddle && shasum -a 256 --check SHA256SUMS)
node scripts/samples.mjs
npm test
```

The vendor script rebuilds the JavaScript bundle, copies the matching WASM runtime and verifies both model archives against pinned checksums. It downloads official weights only if the local archives are missing. The sample script regenerates the OCR text from three fictional PNGs in [assets](assets/). Only use fictional images in this public repository.

## Credits

[PaddleOCR.js](https://github.com/PaddlePaddle/PaddleOCR/tree/main/paddleocr-js), the [detector](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det), [recognizer](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec) and their runtime dependencies are documented in [the PaddleOCR license notices](vendor/paddle/LICENSES.txt).

[Tesseract.js](https://github.com/naptha/tesseract.js), the English model and dependency licenses are documented in [vendor/LICENSES.txt](vendor/LICENSES.txt). [DM Sans](assets/dm-sans-LICENSE.txt) and [Source Serif 4](assets/source-serif-4-LICENSE.txt) are bundled under the SIL Open Font License.
