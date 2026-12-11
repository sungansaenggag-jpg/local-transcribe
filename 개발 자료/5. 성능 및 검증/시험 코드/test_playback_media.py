import copy
import hashlib
from pathlib import Path
import tempfile
from threading import Event
import unittest
import wave
from array import array

from playback_media import inspect_media


class AudioBindingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src = Path(folder.name)/"source"
        self.src.write_bytes(b"selected stream fixture")
        self.pcm = Path(folder.name)/"audio.wav"
        samples = array("h", [0])*16000
        samples[101], samples[15555] = -25001, 32760
        with wave.open(str(self.pcm),"wb") as w:
            w.setparams((1,2,16000,0,"NONE","not compressed"))
            w.writeframes(samples.tobytes())
        digest = hashlib.sha256(self.src.read_bytes()).hexdigest()
        self.state = dict(source=dict(path=str(self.src),track=2),input_sha256=digest,
                          environment=dict(versions=dict(ffmpeg="test")),
                          decoded=dict(path=str(self.pcm),duration_ms=1000,
                                       sha256=hashlib.sha256(self.pcm.read_bytes()).hexdigest(),
                                       binding=dict(input_sha256=digest,track=2,ffmpeg="test")))
        self.result = dict(track=2,duration_ms=1000,input_sha256=digest)

    def inspect(self):
        return inspect_media(self.state,self.result,Event())

    def test_peaks_and_silence(self):
        media = self.inspect()
        expected = [(0,0)]*2048
        for i in range(2048):
            for sample,pair in ((101,(-25001,0)),(15555,(0,32760))):
                if i*16000//2048 <= sample < (i+1)*16000//2048:
                    expected[i]=pair
        self.assertEqual(media.peaks,tuple(expected))
        self.src.write_bytes(b"replaced")
        with self.assertRaises(ValueError):
            media.verify_identity()
        with self.assertRaises(ValueError):
            self.inspect()

    def test_damage_missing_and_duration(self):
        self.result["duration_ms"]=999
        with self.assertRaises(ValueError):
            self.inspect()
        self.result["duration_ms"]=1000
        self.pcm.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.inspect()
        self.pcm.unlink()
        with self.assertRaises(FileNotFoundError):
            self.inspect()

    def test_wrong_track_and_cancel(self):
        other = copy.deepcopy(self.result)
        other["track"]=1
        with self.assertRaises(ValueError):
            inspect_media(self.state,other,Event())
        cancel=Event()
        cancel.set()
        with self.assertRaises(InterruptedError):
            inspect_media(self.state,self.result,cancel)
