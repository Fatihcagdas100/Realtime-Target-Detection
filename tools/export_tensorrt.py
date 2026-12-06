"""YOLO modelini bu bilgisayara ozel sabit 640 FP16 TensorRT engine'e cevir."""

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app_config import MODEL_IMAGE_SIZE, MODEL_PT_PATH  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MODEL_PT_PATH)
    parser.add_argument("--workspace", type=int, default=2, help="TensorRT workspace (GB)")
    parser.add_argument(
        "--keep-onnx",
        action="store_true",
        help="Export sonrasinda ara ONNX dosyasini koru.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    source = args.source.resolve()
    if not source.is_file():
        raise FileNotFoundError(f"PyTorch model bulunamadi: {source}")

    import torch
    from ultralytics import YOLO

    if not torch.cuda.is_available():
        raise RuntimeError("TensorRT export icin CUDA destekli NVIDIA GPU gerekli.")

    output = Path(
        YOLO(str(source), task="detect").export(
            format="engine",
            imgsz=MODEL_IMAGE_SIZE,
            half=True,
            dynamic=False,
            batch=1,
            device=0,
            workspace=args.workspace,
            simplify=False,
            verbose=False,
        )
    ).resolve()
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"TensorRT engine uretilmedi: {output}")

    onnx_path = source.with_suffix(".onnx")
    if not args.keep_onnx and onnx_path.is_file():
        onnx_path.unlink()
    print(f"TensorRT engine hazir: {output} ({output.stat().st_size / 1_048_576:.1f} MiB)")


if __name__ == "__main__":
    main()
