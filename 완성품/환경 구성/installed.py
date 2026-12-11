"""Verify installed wheel RECORD hashes using the product's original verifier."""
from pathlib import Path
import sys

tools = Path(__file__).resolve().parent
sys.path[:0] = [str(tools), str(tools.parent / "프로그램")]
from verify_installation import verify

result = verify(tools.parent / "검증", {}, packages=True)
if not result["ready"]:
    print(str(result["issues"][:4]), file=sys.stderr)
    sys.exit(2)
print(result["checked"])
