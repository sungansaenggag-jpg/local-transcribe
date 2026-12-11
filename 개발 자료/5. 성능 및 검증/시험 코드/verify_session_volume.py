"""Mute only the test process's Core Audio session during hour-long wall-clock playback."""
from contextlib import contextmanager, ExitStack
import ctypes as C
import os
from uuid import UUID

P=C.c_void_p
def guid(value):
    return C.create_string_buffer(UUID(value).bytes_le)
def invoke(obj,index,types,*args):
    table=C.cast(obj,C.POINTER(C.POINTER(P))).contents
    fn=C.WINFUNCTYPE(C.c_long,P,*types)(table[index])
    result=fn(obj,*args)
    if result<0:raise OSError(f"Core Audio HRESULT {result & 0xffffffff:08x}")
    return result

@contextmanager
def muted_test_session():
    ole=C.oledll.ole32
    with ExitStack() as stack:
        # Tk initializes COM on this thread. Balance a successful additional initialization.
        result=C.windll.ole32.CoInitializeEx(None,2)
        if result>=0:stack.callback(ole.CoUninitialize)
        def ref():
            value=P()
            def release():
                if value:invoke(value,2,[])
            stack.callback(release)
            return value
        enum=ref()
        ole.CoCreateInstance(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"),None,1,
                             guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),C.byref(enum))
        endpoint=ref()
        invoke(enum,4,[C.c_int,C.c_int,P],0,1,C.byref(endpoint))
        manager=ref()
        invoke(endpoint,3,[P,C.c_ulong,P,P],guid("BFA971F1-4D5E-40BB-935E-967039BFBEE4"),1,None,C.byref(manager))
        control=ref()
        invoke(manager,3,[P,C.c_ulong,P],None,0,C.byref(control))
        owner=ref()
        invoke(control,0,[P,P],guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"),C.byref(owner))
        pid=C.c_ulong()
        invoke(owner,14,[P],C.byref(pid))
        if pid.value!=os.getpid():raise RuntimeError("Cannot establish exclusive test-session ownership")
        volume=ref()
        invoke(manager,4,[P,C.c_ulong,P],None,0,C.byref(volume))
        initial=C.c_int()
        invoke(volume,6,[P],C.byref(initial))
        invoke(volume,5,[C.c_int,P],1,None)
        stack.callback(invoke,volume,5,[C.c_int,P],initial.value,None)
        yield
