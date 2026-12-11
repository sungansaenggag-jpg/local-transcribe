"""Bounded Windows waveOut PCM queue. All positions are native sample frames."""
import ctypes as C
import wave

U32 = C.c_uint32
WORD = C.c_uint16
PTR = C.c_void_p
SIZE = C.c_size_t


class Format(C.Structure):
    _pack_ = 2
    _fields_ = [("tag", WORD), ("channels", WORD), ("rate", U32), ("byte_rate", U32),
                ("align", WORD), ("bits", WORD), ("extra", WORD)]


class Header(C.Structure):
    _fields_ = [("data", PTR), ("length", U32), ("recorded", U32), ("user", SIZE),
                ("flags", U32), ("loops", U32), ("next", PTR), ("reserved", SIZE)]


class DeviceTime(C.Structure):
    _fields_ = [("kind", U32), ("value", U32), ("padding", U32)]


api = C.WinDLL("winmm")
for name, args in {
    "Open": [C.POINTER(PTR), U32, C.POINTER(Format), SIZE, SIZE, U32],
    "GetPosition": [PTR, C.POINTER(DeviceTime), U32],
    "PrepareHeader": [PTR, C.POINTER(Header), U32],
    "UnprepareHeader": [PTR, C.POINTER(Header), U32],
    "Write": [PTR, C.POINTER(Header), U32],
    "Reset": [PTR], "Pause": [PTR], "Restart": [PTR], "Close": [PTR],
    "GetErrorTextW": [U32, C.c_wchar_p, U32],
}.items():
    fn = getattr(api, "waveOut" + name)
    fn.argtypes, fn.restype = args, U32


def check(code):
    if code:
        msg = C.create_unicode_buffer(256)
        api.waveOutGetErrorTextW(code, msg, len(msg))
        raise OSError(f"오디오 출력 장치 오류 {code} · {msg.value}")


class Output:
    chunk = 3200
    slots = 4

    def __init__(self, media, start, end):
        media.verify_identity()
        if not 0 <= start < end <= media.frames:
            raise ValueError("음원 범위를 확인하세요.")
        self.start, self.end, self.submitted = start, end, start
        self.buffers = []
        self.handle = PTR()
        self.reader = wave.open(str(media.pcm), "rb")
        try:
            self.reader.setpos(start)
            fmt = Format(1, 1, 16000, 32000, 2, 16, 0)
            check(api.waveOutOpen(C.byref(self.handle), 0xffffffff, C.byref(fmt), 0, 0, 0))
            self.pause()
            self.fill()
            self.resume()
        except Exception:
            self.close()
            raise

    def fill(self):
        while len(self.buffers) < self.slots and self.submitted < self.end:
            count = min(self.chunk, self.end - self.submitted)
            data = self.reader.readframes(count)
            if len(data) != 2 * count:
                raise ValueError("재생할 PCM 데이터가 부족합니다.")
            block = C.create_string_buffer(data, len(data))
            header = Header(data=C.addressof(block), length=len(data))
            check(api.waveOutPrepareHeader(self.handle, C.byref(header), C.sizeof(header)))
            self.buffers.append((header, block))
            check(api.waveOutWrite(self.handle, C.byref(header), C.sizeof(header)))
            self.submitted += count

    def position(self):
        clock = DeviceTime(kind=2)
        check(api.waveOutGetPosition(self.handle, C.byref(clock), C.sizeof(clock)))
        if clock.kind == 2:
            frames = clock.value
        elif clock.kind == 4:
            frames = clock.value // 2
        elif clock.kind == 1:
            frames = clock.value * 16
        else:
            raise OSError("출력 장치가 사용할 수 있는 재생 시각을 제공하지 않습니다.")
        return min(self.end, self.start + frames)

    def pump(self):
        while self.buffers and self.buffers[0][0].flags & 1:
            header = self.buffers[0][0]
            check(api.waveOutUnprepareHeader(self.handle, C.byref(header), C.sizeof(header)))
            self.buffers.pop(0)
        self.fill()
        if not self.buffers:
            return self.end, True
        return self.position(), False

    def pause(self):
        check(api.waveOutPause(self.handle))

    def resume(self):
        check(api.waveOutRestart(self.handle))

    def close(self):
        try:
            if self.handle:
                # Try to close even if the output endpoint vanished during reset.
                api.waveOutReset(self.handle)
                while self.buffers:
                    header = self.buffers[0][0]
                    if api.waveOutUnprepareHeader(self.handle, C.byref(header), C.sizeof(header)):
                        break
                    self.buffers.pop(0)
                code = api.waveOutClose(self.handle)
                if code != 5:  # MMSYSERR_INVALHANDLE: Windows already released this handle.
                    check(code)
                self.handle = PTR()
                self.buffers.clear()
        finally:
            self.reader.close()
