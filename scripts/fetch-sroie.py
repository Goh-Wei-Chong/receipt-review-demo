"""Fetch the 20 original SROIE test scans used by evaluate.mjs. Standard library only."""

import argparse
import hashlib
import json
import random
import re
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

REVISION = "bffe40c26759f3376ec2b3ae9031dbba54cd587c"
SAMPLE_SHA256 = "af3d3c9a99521a24da13990396af89254887b56c51ec153b4be3d3bfeeabbf01"
ROWS = sorted(random.Random(20261232).sample(range(361), 20))


def fetch(url, *, check_revision=False):
    source = urlsplit(url)
    if source.scheme != "https" or source.netloc not in {
        "datasets-server.huggingface.co",
        "huggingface.co",
    }:
        raise ValueError("Unexpected dataset host.")
    with urlopen(url, timeout=60) as response:
        if check_revision and response.headers.get("X-Revision") != REVISION:
            raise ValueError("The Dataset Viewer no longer serves the pinned revision.")
        limit = 10 * 1024 * 1024
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Dataset response exceeded 10 MiB.")
        return data


def read_row(index):
    query = urlencode(
        {
            "dataset": "jsdnrs/ICDAR2019-SROIE",
            "config": "default",
            "split": "test",
            "offset": index,
            "length": 1,
        }
    )
    url = "https://datasets-server.huggingface.co/rows?" + query
    page = json.loads(fetch(url, check_revision=True))
    (cell,) = page["rows"]
    if page.get("partial") or cell.get("truncated_cells") or cell["row_idx"] != index:
        raise ValueError(f"Incomplete or mismatched test row {index}.")
    return cell["row"]


def day_first(value):
    value = value.replace("-", "/")
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%d %b %Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Unexpected date format.")


def download(output):
    images = output / "images"
    output.mkdir()
    images.mkdir()
    labels, transcripts = [], {}
    sample = hashlib.sha256()
    for index in ROWS:
        row = read_row(index)
        key = "sroie-test-" + row["key"]
        if not re.fullmatch(r"sroie-test-[A-Za-z0-9]+", key) or key in transcripts:
            raise ValueError(f"Invalid or duplicate ID at test row {index}.")
        fields = row["entities"]
        label = {
            "id": key,
            "merchant_name": " ".join(fields["company"].split()),
            "transaction_date": day_first(fields["date"]),
            "total_amount": re.sub(r"^(?:RM|\$)\s*", "", fields["total"]),
        }
        transcripts[key] = "\n".join(row["words"])
        image = fetch(row["image"]["src"])
        sample.update(hashlib.sha256(image).digest())
        sample.update(json.dumps([label, transcripts[key]], sort_keys=True).encode())
        (images / f"{key}.jpg").write_bytes(image)
        labels.append(json.dumps(label) + "\n")

    if sample.hexdigest() != SAMPLE_SHA256:
        raise ValueError("Images or annotations differ from the published sample.")
    (output / "refs.json").write_text(json.dumps(transcripts), encoding="utf-8")
    (output / "labels.jsonl").write_text("".join(labels), encoding="utf-8")
    print(f"Verified {len(labels)} original SROIE scans and annotations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="New directory outside this repository"
    )
    args = parser.parse_args()
    try:
        download(args.output)
    except (URLError, TimeoutError):
        parser.error("Dataset download failed. Retry with a new output directory.")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
