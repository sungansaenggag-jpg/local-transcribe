import unittest

from result_screen import speaker_name, timeline, timestamp


class ReaderTests(unittest.TestCase):
    def test_gap_ties_and_suspect_timing_keep_each_item_once(self):
        segments = [{"start_ms":10},{"start_ms":30},{"start_ms":25}]
        regions = [{"start_ms":0},{"start_ms":10},{"start_ms":24},{"start_ms":40}]
        self.assertEqual(timeline(segments,regions),[
            ("region",0),("segment",0),("region",1),("region",2),
            ("segment",1),("segment",2),("region",3)])
        self.assertEqual(timeline([],regions),[("region",i) for i in range(4)])

    def test_speaker_evidence_does_not_assign_an_unknown_voice(self):
        self.assertEqual(speaker_name({}),"화자 정보 없음")
        self.assertEqual(speaker_name({"speaker":None}),"화자 미상")
        segment = {"speaker":"SPEAKER_01","units":[{"speaker":"SPEAKER_00"},{"speaker":None},
                                                  {"speaker":"SPEAKER_01"},{"speaker":"SPEAKER_00"}]}
        self.assertEqual(speaker_name(segment),"화자 00 / 화자 미상 / 화자 01")

    def test_long_audio_and_millisecond_bounds(self):
        self.assertEqual(timestamp(3600001),"1:00:00.001")
        self.assertEqual(timestamp(18000),"00:18")
