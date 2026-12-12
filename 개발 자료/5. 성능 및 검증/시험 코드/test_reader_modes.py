"""Real Tk controls with in-memory synthetic revisions. No model, network or saved job."""
import copy
import tkinter as tk
import unittest
from unittest.mock import patch

from desktop_app import Desktop
from result_screen import PAGE_SIZE, context_span, evidence, warning_rows


def region(ms, *kinds):
    return dict(start_ms=ms, end_ms=ms+1000, signals=[
        dict(start_ms=ms, end_ms=ms+1000, reason=kind) for kind in kinds])


class WarningTests(unittest.TestCase):
    def test_leading_adjacent_and_trailing_regions_keep_original_indices(self):
        warnings = [region(t, "speech_gap") for t in (0, 1000, 2000, 4000)]
        self.assertEqual(warning_rows([dict(start_ms=500), dict(start_ms=2000)], warnings),
                         [[0, 1], [2, 3]])
        self.assertEqual(warning_rows([], warnings), [[0], [1], [2], [3]])

    def test_context_is_clamped_without_changing_request(self):
        item = region(90, "unusual_timing")
        self.assertEqual(context_span(item, 1300), dict(start_ms=0, end_ms=1300))
        self.assertEqual((item["start_ms"], item["end_ms"]), (90, 1090))

    def test_reasons_preserve_sources_and_timing_evidence(self):
        item = region(0, "speech_gap", "speech_gap", "unusual_timing")
        for sig,source in zip(item["signals"], ("community1","pyannote_vad")):
            sig.update(detail="speech_without_text_time", source=source)
        item["signals"][2].update(detail="long_unit", end_ms=1623)
        description = evidence(item)
        for part in ("1.623", "화자 발언 구간", "음성 감지 구간"):
            self.assertIn(part,description)


class ReaderControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.errors = []
        cls.root.report_callback_exception = lambda *args: cls.errors.append(args[1])
        with patch.object(Desktop, "async_call"):
            cls.app = Desktop(cls.root)
        cls.app.busy = False
        cls.app.state = dict(source={"path":"example.wav"}, status="completed",
                             revision_id="sample", effective_settings={})
        cls.root.geometry("820x700")
        cls.root.deiconify()

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def tearDown(self):
        self.root.update()
        if self.errors:
            raise self.errors.pop()

    def open(self, warnings, count=PAGE_SIZE+3):
        segments = [dict(start_ms=i*3000, end_ms=i*3000+2900,
                         text="본문 확인 "*(60 if i==3 else 1)) for i in range(count)]
        self.app.display(dict(result=dict(segments=segments, revision_id="sample", duration_ms=150000),
                              quality=dict(regions=warnings)))
        self.root.update()
        return self.app.reader

    def test_related_controls_and_details_precede_the_next_divider(self):
        r = self.open([region(0,"text_repetition")],2)
        r.tabs[1].invoke()
        for opened in (False,True):
            if opened:
                r.controls[0].invoke()
            self.root.update()
            t = r.text
            start, end = t.tag_ranges("divider")
            self.assertTrue(t.compare("issue0","<",start))
            self.assertTrue(t.compare(end,"==","row1"))
            self.assertGreater(t.dlineinfo("row1")[1],t.dlineinfo(start)[1])
            if opened:
                self.assertTrue(t.compare("actions","<",start))
            else:
                strip = r.strips[0]
                self.assertIn("듣기",strip.listen.cget("text"))
                self.assertTrue(t.compare(str(strip),"<",start))

    def test_gap_between_utterances_is_separate_from_gap_inside(self):
        between = region(2900,"speech_gap")
        between["end_ms"] = between["signals"][0]["end_ms"] = 3000
        r = self.open([region(1000,"speech_gap"),between],2)
        r.tabs[1].invoke()
        self.root.update()
        self.assertIsNone(r.gap_label(0))
        self.assertEqual(r.gap_label(1),"발언 사이 공백")
        t = r.text
        first,_,last,_ = t.tag_ranges("divider")
        self.assertTrue(t.compare("issue0","<",first))
        self.assertTrue(t.compare("issue1",">",first))
        self.assertTrue(t.compare("issue1","<",last))
        self.assertEqual(r.shown,[0,1])

    def test_combined_badge_opens_every_original_issue_despite_old_filter(self):
        warnings = [region(0,"text_repetition"),region(1200,"unusual_timing")]
        r = self.open(warnings,2)
        r.tabs[1].invoke()
        r.filter_box.current(1)
        r.filter_box.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(r.shown,[0])
        r.tabs[0].invoke()
        self.assertIs(r.controls[0],r.controls[1])
        self.assertIn("2",r.controls[0].cget("text"))
        r.controls[0].invoke()
        self.root.update()
        self.assertTrue(r.review)
        self.assertEqual(r.shown,[0,1])
        self.assertIsNot(r.controls[0],r.controls[1])
        r.player.mode = "ready"
        with patch.object(r.player,"listen") as listen:
            for i,warning in enumerate(warnings):
                r.strips[i].listen.invoke()
                listen.assert_called_with(warning)

    def test_times_and_actions_align_for_long_and_short_labels(self):
        r = self.open([region(100,"unusual_timing"),region(3000,"text_repetition","speech_gap")],2)
        r.tabs[1].invoke()
        try:
            for width in (820,440):
                self.root.geometry(f"{width}x760")
                self.root.update()
                a,b = r.strips.values()
                for key in ("time","listen","detail"):
                    first,second = getattr(a,key),getattr(b,key)
                    self.assertTrue(first.winfo_ismapped() and second.winfo_ismapped())
                    self.assertEqual(first.winfo_rootx(),second.winfo_rootx())
                self.assertLessEqual(b.kind.winfo_reqheight(),b.winfo_height())
                self.assertLessEqual(b.time.winfo_rootx()+b.time.winfo_reqwidth(),b.listen.winfo_rootx())
                self.assertLessEqual(b.detail.winfo_rootx()+b.detail.winfo_width(),b.winfo_rootx()+b.winfo_width())
        finally:
            self.root.geometry("820x700")
            self.root.update()

    def test_wave_hint_works_while_native_dropdown_owns_focus(self):
        player = self.open([],1).player
        with patch.object(player.canvas,"focus_get",side_effect=KeyError("popdown")), \
             patch.object(player,"media") as media:
            media.frames = 32000
            player.mode = "ready"
            for event,shown in (("Enter",True),("Leave",False),("FocusIn",True),("FocusOut",False)):
                player.canvas.event_generate("<"+event+">")
                self.root.update()
                self.assertEqual("5초" in player.state_label.cget("text"),shown)
            player.mode = "playing"
            player.update_position()
            player.canvas.event_generate("<Enter>")
            self.assertEqual(player.state_label.cget("text"),"재생 중")
            player.mode = "legacy"

    def test_strips_do_not_keep_old_callbacks_on_revision_change(self):
        r = self.open([region(0,"unusual_timing")],2)
        r.tabs[1].invoke()
        strip = r.strips[0]
        r.controls[0].invoke()
        self.assertIs(r.strips[0],strip)
        r = self.open([region(3000,"text_repetition")],2)
        r.tabs[1].invoke()
        self.assertFalse(strip.winfo_exists())
        self.assertEqual(r.strips[0].time.cget("text"),"00:03")

    def test_switch_keeps_wrapped_line_and_single_detail(self):
        r = self.open([region(3000, "text_repetition"), region(9500, "speech_gap")])
        self.assertFalse(r.review)
        r.text.yview("speech3+160c")
        self.root.update()
        start = r.anchor()
        self.assertEqual(start[0],"speech3")
        self.assertGreater(start[1],0)
        for tab in (1,0):
            r.tabs[tab].invoke()
            self.root.update()
            self.assertEqual(r.anchor(),start)
        r.controls[1].invoke()
        self.assertEqual(r.active,1)
        self.assertIn("#2", r.text.get("1.0","end"))
        r.controls[1].invoke()
        self.assertIsNone(r.active)
        self.assertNotIn("#2", r.text.get("1.0","end"))

    def test_long_utterance_opens_details_in_view(self):
        r = self.open([region(9500,"speech_gap")])
        self.root.geometry("440x600")
        self.root.update()
        try:
            r.controls[0].invoke()
            self.root.update()
            self.assertIsNotNone(r.text.dlineinfo("explanation"))
            self.assertIsNotNone(r.text.dlineinfo("actions"))
        finally:
            self.root.geometry("820x700")
            self.root.update()

    def test_previous_next_cross_pages_and_preserve_combined_warning(self):
        warnings = [region(100,"unusual_timing","speech_gap"), region(124000,"speech_gap")]
        original = copy.deepcopy(warnings)
        r = self.open(warnings)
        r.tabs[1].invoke()
        for expected in (0,1,0):
            r.next.invoke()
            self.assertEqual((r.page,r.active),(expected,expected))
        r.previous.invoke()
        self.assertEqual(r.active,1)
        r.filter_box.current(r.types.index("unusual_timing"))
        r.filter_box.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(r.shown,[0])
        r.next.invoke()
        self.assertEqual((r.page,r.active),(0,0))
        r.tabs[0].invoke()
        self.assertEqual(r.shown,[0,1])
        self.assertEqual(warnings,original)

    def test_warning_only_and_empty_revision(self):
        r = self.open([region(100,"weak_audio_support")],0)
        r.controls[0].invoke()
        self.assertEqual(r.active,0)
        r = self.open([],0)
        r.tabs[1].invoke()
        self.assertEqual(r.next.cget("state"),"disabled")
        self.assertEqual(r.shown,[])
        self.assertIn("전사된 발언이 없습니다",r.text.get("1.0","end"))

    def test_retry_selects_exact_interval_after_context_play(self):
        r = self.open([region(3100,"speech_gap")])
        r.controls[0].invoke()
        r.player.mode = "ready"
        with patch.object(r.player,"listen") as listen:
            r.play_context(self.app.issues[0])
            listen.assert_called_once_with(dict(start_ms=1100,end_ms=6100))
        r.retry_issue(0)
        self.root.update()
        self.assertEqual(self.app.valid_range(),dict(start_ms=3100,end_ms=4100))
        self.assertEqual(self.app.regions.selection(),("0",))
        self.app.read_button.invoke()
