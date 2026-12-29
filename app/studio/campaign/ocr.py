"""Optional, local-only CTC recognizer for a known monetary line.

The model has no authority to waive a failing rule or pixel check. The caller
must explicitly supply a local ONNX and its dependencies. No downloads.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from ..models import StudioError
from ..project import sha


class PriceReader:
    def __init__(self, model):
        path = Path(model)
        if not path.is_file() or path.suffix.lower() != ".onnx":
            raise StudioError("OCR_UNAVAILABLE", "请指定带字符表的本地识别模型", exit_code=2)
        try:
            import numpy as np
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.inter_op_num_threads = options.intra_op_num_threads = 1
            self.runtime = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
            self.np = np
            self.signature = sha(path)
            self.input = self.runtime.get_inputs()[0]
            self.characters = [""]+self.runtime.get_modelmeta().custom_metadata_map["character"].split("\n")
            size = self.runtime.get_outputs()[0].shape[-1]
            if size == len(self.characters)+1:
                self.characters.append(" ")
            if len(self.characters) != size or self.input.shape[1:3] != [3, 48]:
                raise ValueError("Expected a three-channel, 48-pixel-high CTC recognizer")
        except Exception as exc:
            raise StudioError("OCR_UNAVAILABLE", "本地 OCR 引擎、字符表或识别模型不可用", exit_code=2,
                              reason=str(exc)[:300]) from exc

    def read(self, frame, region):
        np = self.np
        patch = frame.crop(region).convert("L")
        patch = ImageOps.autocontrast(patch, cutoff=1)
        width = min(296, max(1, round(patch.width*38/patch.height)))
        image = Image.new("L", (width+16, 48), 255)
        image.paste(patch.resize((width, 38), Image.Resampling.LANCZOS), (8, 5))
        pixels = np.zeros((1, 3, 48, 320), dtype=np.float32)
        pixels[0, :, :, :image.width] = np.asarray(image, dtype=np.float32)/127.5-1
        try:
            logits = self.runtime.run(None, {self.input.name: pixels})[0][0]
        except Exception as exc:
            raise StudioError("OCR_UNAVAILABLE", "识别模型推理失败", reason=str(exc)[:300]) from exc
        last, tokens, scores = 0, [], []
        for i, idx in enumerate(logits.argmax(axis=-1)):
            if idx and idx != last:
                tokens.append(self.characters[idx])
                scores.append(float(logits[i, idx]))
            last = idx
        result = "".join(tokens).strip()
        confidence = min(scores) if scores else 0
        return dict(text=result, confidence=round(confidence, 4), model_sha256=self.signature,
                    status="read" if result and result.isascii() and result.isdigit()
                    and confidence >= .8 else "unknown")
