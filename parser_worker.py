import json
import sys

from uploads import extract

if __name__ == "__main__":
    raw = sys.stdin.buffer.read(8388609)
    if len(raw) > 8388608:
        raise ValueError("Too large")
    result = extract(raw, sys.argv[1], ocr_enabled="--ocr" in sys.argv)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode())
