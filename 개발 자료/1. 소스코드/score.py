"""Compare a full reference and a stage-one revision locally. No network or writes."""
import json
from pathlib import Path
import sys
import unicodedata


def normalized(text):
    return "".join(ch for ch in unicodedata.normalize("NFC", text)
                   if not ch.isspace() and not unicodedata.category(ch).startswith("P"))


def score(reference, actual):
    target = normalized(reference)
    got = normalized(actual)
    if not target:
        raise ValueError("채점할 기준 글자가 없습니다.")
    # Keep the edit breakdown of the minimum-cost alignment (substitution wins ties).
    row = [(k, 0, 0, k) for k in range(len(got) + 1)]
    for i, char in enumerate(target, 1):
        following = [(i, 0, i, 0)]
        for j, other in enumerate(got, 1):
            if char == other:
                following.append(row[j-1])
                continue
            cost, sub, delete, insert = row[j-1]
            substitute = (cost+1, sub+1, delete, insert)
            cost, sub, delete, insert = row[j]
            remove = (cost+1, sub, delete+1, insert)
            cost, sub, delete, insert = following[-1]
            add = (cost+1, sub, delete, insert+1)
            following.append(min((substitute, remove, add), key=lambda x: x[0]))
        row = following
    cost, sub, delete, insert = row[-1]
    return dict(reference_chars=len(target), substitutions=sub, deletions=delete, insertions=insert,
                errors=cost, cer_percent=round(100*cost/len(target), 3))


if __name__ == "__main__":
    ref = Path(sys.argv[1]).read_text("utf-8-sig")
    result = json.loads(Path(sys.argv[2]).read_bytes())
    print(json.dumps(score(ref, " ".join(s["text"] for s in result["segments"]))))
