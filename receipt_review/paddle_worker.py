"""One isolated PP-OCRv6 job. Input and output use pipes, never receipt paths."""

from __future__ import annotations

import json
import math
import sys
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path

from PIL import Image

MODELS = {
    "Det": "PP-OCRv6_det_small.onnx",
    "Rec": "PP-OCRv6_rec_small.onnx",
    "Cls": "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
}


def model_paths() -> dict[str, str]:
    spec = find_spec("rapidocr")
    if spec is None or not spec.origin or find_spec("onnxruntime") is None:
        raise FileNotFoundError("Missing OCR package")
    root = Path(spec.origin).parent / "models"
    paths = {}
    for stage, name in MODELS.items():
        path = root / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError("Missing bundled OCR model")
        paths[f"{stage}.model_path"] = str(path)
    return paths


def recognize(content: bytes) -> dict:
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    import cv2
    from rapidocr import RapidOCR

    with Image.open(BytesIO(content)) as image:
        width, height = image.size
    if max(width, height) > 2000 or min(width, height) < 32:
        return {"lines": [], "inverted": False}

    # The detector controls peak memory. Keep near-square inputs below
    # roughly 1.2 MP, without shrinking the source crops for recognition.
    ratio = max(width, height) / min(width, height)
    limit = min(1280, int(math.sqrt(1_200_000 * ratio)))
    cv2.setNumThreads(1)

    class OrientedReader(RapidOCR):
        inverted = False

        def cls_and_rotate(self, img):
            # The built-in classifier fixes each crop. Retain the majority
            # direction as well so an inverted page is sorted top to bottom.
            crops, result = super().cls_and_rotate(img)
            flags = self.get_rotated_180_flags(result) or []
            self.inverted = bool(sum(flags) > len(flags) / 2)
            return crops, result

    reader = OrientedReader(
        params={
            **model_paths(),
            "Global.log_level": "error",
            "Global.use_preprocess_img": False,
            "Global.use_vertical_padding": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Det.limit_type": "max",
            "Det.limit_side_len": limit,
            "Det.max_candidates": 300,
            "Rec.rec_batch_num": 4,
        }
    )
    result = reader(content)
    lines = []
    if result.boxes is not None and getattr(result, "txts", None):
        for box, word, score in zip(
            result.boxes, result.txts, result.scores, strict=True
        ):
            lines.append([box.tolist(), word, float(score)])
    return {"lines": lines, "inverted": reader.inverted}


if __name__ == "__main__":
    response = recognize(sys.stdin.buffer.read())
    sys.stdout.write(json.dumps(response, allow_nan=False))
