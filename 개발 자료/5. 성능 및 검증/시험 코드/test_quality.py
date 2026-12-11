import unittest
from quality import review_result


def span(a,b,**kwargs):
    return dict(start_ms=a,end_ms=b,**kwargs)


class QualityTests(unittest.TestCase):
    def test_overlapping_units_have_a_reviewable_segment(self):
        units = [span(0,700,text="one",time_source="aligned"),span(600,900,text="two",time_source="aligned")]
        seg = span(0,1000,text="one two",id="s",units=units)
        regions = review_result(dict(applied_language="en",segments=[seg]))["regions"]
        self.assertEqual(regions[0]["signals"][0]["detail"],"invalid_or_overlapping_unit")

    def test_missing_evidence_is_not_silence(self):
        data = dict(segments=[span(0,1800,id="s",text="정상 발언")],applied_language="ko")
        self.assertFalse(review_result(data)["regions"])
        data["vad_evidence"] = {"groups":[]}
        signal = review_result(data)["regions"][0]["signals"][0]
        self.assertEqual(signal["reason"], "weak_audio_support")

    def test_actual_repetition_is_only_a_flag(self):
        rows = [span(i*2000,i*2000+1500,id=str(i),text="오늘은 같은 문장을 반복합니다.") for i in range(2)]
        data = dict(segments=rows, speaker_turns=rows, applied_language="ko")
        signals = review_result(data)["regions"][0]["signals"]
        self.assertEqual([s["reason"] for s in signals], ["text_repetition"])
        self.assertEqual(len(data["segments"]),2)
