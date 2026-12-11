"""Historical entry point for the product's offline RX 7900 XTX diagnostic."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"완성품/프로그램"))
from amd_probe import main

if __name__ == "__main__":
    raise SystemExit(main())
