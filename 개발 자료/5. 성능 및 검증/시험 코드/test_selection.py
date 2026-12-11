import tempfile
import unittest
import wave
from pathlib import Path
from audio_input import inspect_audio, decode
from runtime import BASE
from selection import original_selection, compare


class SelectionTests(unittest.TestCase):
    def test_middle_replacement_retains_adjacent_edits_and_offsets(self):
        source = "수정한앞 가운데 수정한뒤"
        units = []
        for i, word in enumerate(source.split()):
            start = source.index(word)
            units.append(dict(text=word, char_start=start, char_end=start+len(word),
                              start_ms=100*i, end_ms=100*i+90, time_source="aligned"))
        segment = dict(id="edited", text=source, units=units, start_ms=0, end_ms=300)
        window = dict(start_ms=95, end_ms=195, read_start_ms=0, read_end_ms=300)
        decoded = [dict(text=" 교체", words=[dict(text=" 교체", start_ms=100, end_ms=185)])]
        result = compare(dict(segments=[segment]), decoded, window, "sample")
        self.assertEqual(result["apply_blocks"], [])
        self.assertEqual((result["before"],result["after"]),("가운데","교체"))
        self.assertEqual(result["neighbors"]["left"][0]["text"],"수정한앞")
        self.assertEqual(result["neighbors"]["right"][0]["text"],"수정한뒤")
        groups, _ = original_selection([segment],95,195)
        for label in ("left","right"):
            piece = groups[label][0]
            unit = piece["units"][0]
            self.assertEqual(piece["text"][unit["char_start"]:unit["char_end"]],unit["text"])

    def test_partial_decode_matches_full_pcm(self):
        source = inspect_audio(str(BASE/"시험 음성/03-한국어-모델비교.wav"))
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp)/"full.wav"
            decode(source,full)
            for a,b in [(0,2500),(17800,18500),(35000,36067)]:
                clip = Path(tmp)/f"{a}.wav"
                decode(source,clip,(a,b))
                with wave.open(str(full)) as original, wave.open(str(clip)) as trimmed:
                    original.setpos(a*16)
                    self.assertEqual(original.readframes((b-a)*16),trimmed.readframes(trimmed.getnframes()))

    def test_uncertain_original_and_crossing_candidate(self):
        seg = dict(id="s",start_ms=0,end_ms=2000,text="원래 문장")
        window = dict(start_ms=500,end_ms=1500,read_start_ms=0,read_end_ms=2000)
        decoded = [dict(text=" 단어",words=[dict(text=" 단어",start_ms=400,end_ms=1000)])]
        result = compare(dict(segments=[seg]),decoded,window,"id")
        self.assertIn("original_boundary_uncertain",result["apply_blocks"])
        self.assertIn("candidate_crosses_boundary",result["apply_blocks"])
        self.assertFalse(original_selection([seg],0,2000)[1])
