"""Half-open selection and conservative splice rules, independent of the ASR engine."""
from collections import Counter
from difflib import SequenceMatcher


def side(start, end, a, b):
    if end <= a:
        return "left"
    if start >= b:
        return "right"
    if a <= start < end <= b:
        return "center"
    return "crossing"


def fragment(seg, group, label):
    first, last = group[0], group[-1]
    offset = first["char_start"]
    units = [u | dict(char_start=u["char_start"]-offset, char_end=u["char_end"]-offset) for u in group]
    return seg | dict(id=seg["id"]+"."+label, text=seg["text"][offset:last["char_end"]],
                      start_ms=first["start_ms"], end_ms=last["end_ms"], units=units)


def original_selection(segments, a, b):
    groups = {"left": [], "center": [], "right": []}
    problems = []
    for seg in segments:
        label = side(seg["start_ms"], seg["end_ms"], a, b)
        if label != "crossing":
            if any(u.get("start_ms") is not None and u.get("end_ms") is not None
                   and side(u["start_ms"],u["end_ms"],a,b) != label for u in seg.get("units", [])):
                problems.append("original_unit_outside_segment")
            groups[label].append(seg)
            continue
        units = seg.get("units", [])
        sides = {"left": [], "center": [], "right": []}
        cursor = 0
        previous_end = seg["start_ms"]
        for u in units:
            x, y = u.get("start_ms"), u.get("end_ms")
            if (u.get("time_source") not in ("aligned","asr_word_estimate") or x is None or y is None
                or x < previous_end or y <= x or seg["text"][cursor:u["char_start"]].strip()
                or seg["text"][u["char_start"]:u["char_end"]] != u["text"]):
                break
            label = side(x, y, a, b)
            if label == "crossing":
                break
            sides[label].append(u)
            previous_end, cursor = y, u["char_end"]
        else:
            if units and not seg["text"][cursor:].strip():
                for label, values in sides.items():
                    if values:
                        groups[label].append(fragment(seg, values, label))
                continue
        # Keep ambiguous source context available to compare, never splice it.
        groups["center"].append(seg)
        problems.append("original_boundary_uncertain")
    return groups, problems


def speaker_for(turns, start, end):
    overlaps = Counter()
    for t in turns:
        duration = min(t["end_ms"],end)-max(t["start_ms"],start)
        if duration > 0:
            overlaps[t["speaker"]] += duration
    return overlaps.most_common(1)[0][0] if overlaps else None


def candidate_selection(data, decoded, request, candidate_id):
    a, b = request["start_ms"], request["end_ms"]
    proposed = []
    issues = []
    for i, seg in enumerate(decoded):
        full_words = seg["words"]
        known = "".join(w["text"] for w in full_words).strip()
        if known != seg["text"].strip():
            issues.append("unlocated_candidate_text")
        kept = []
        for word in full_words:
            x, y = word["start_ms"], word["end_ms"]
            if not request["read_start_ms"] <= x < y <= request["read_end_ms"]:
                issues.append("invalid_candidate_time")
            location = side(x,y,a,b)
            if location == "crossing":
                issues.append("candidate_crosses_boundary")
            if location == "center":
                kept.append(word)
        if not kept:
            continue
        text = "".join(w["text"] for w in kept)
        units = []
        offset = 0
        for w in kept:
            token = w["text"].strip()
            start = offset + len(w["text"]) - len(w["text"].lstrip())
            offset += len(w["text"])
            if not token:
                continue
            unit = dict(text=token, char_start=start, char_end=start+len(token), start_ms=w["start_ms"],
                        end_ms=w["end_ms"], time_source="asr_word_estimate", score=None)
            if "speaker_turns" in data:
                unit["speaker"] = speaker_for(data["speaker_turns"], w["start_ms"], w["end_ms"])
            units.append(unit)
        if not units:
            continue
        lead = len(text)-len(text.lstrip())
        for u in units:
            u["char_start"] -= lead
            u["char_end"] -= lead
        row = dict(id=f"retry-{candidate_id}-{i}", text=text.strip(), start_ms=units[0]["start_ms"],
                   end_ms=units[-1]["end_ms"], units=units, unit_type="decoder_word", time_source="asr_word_estimate",
                   source_candidate_id=candidate_id)
        if "speaker_turns" in data:
            row["speaker"] = speaker_for(data["speaker_turns"], row["start_ms"], row["end_ms"])
        proposed.append(row)
    sequence = [u for row in proposed for u in row["units"]]
    if any(u["start_ms"] < prev["end_ms"] for prev,u in zip(sequence,sequence[1:])):
        issues.append("candidate_times_overlap")
    if not proposed:
        issues.append("no_timed_candidate_in_center")
    return proposed, issues


def compare(data, decoded, request, candidate_id):
    groups, issues = original_selection(data["segments"],request["start_ms"],request["end_ms"])
    proposed, timing = candidate_selection(data,decoded,request,candidate_id)
    before = " ".join(s["text"] for s in groups["center"])
    after = " ".join(s["text"] for s in proposed)
    edits = [dict(operation=tag, before=before[i:j], after=after[k:l])
             for tag,i,j,k,l in SequenceMatcher(None,before,after,autojunk=False).get_opcodes() if tag!="equal"]
    neighbors = {side: [{k:seg[k] for k in ("id","start_ms","end_ms","text")} for seg in group]
                 for side,group in (("left",groups["left"][-1:]),("right",groups["right"][:1]))}
    return dict(before=before, after=after, differences=edits, proposed=proposed, neighbors=neighbors,
                before_includes_context=bool(issues), apply_blocks=sorted(set(issues+timing)))
