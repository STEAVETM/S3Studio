"""The analysis preference uses hardware slots, not CUDA's separate enumeration."""
import ctypes as ct
from functools import lru_cache
import os
from typing import NamedTuple
from uuid import UUID


class Adapter(NamedTuple):
    index: int                 # DXGI index, also the DirectML device_id
    name: str
    vendor: int
    luid: bytes


class _Desc(ct.Structure):
    _fields_ = [('description', ct.c_wchar * 128), ('vendor', ct.c_uint32),
                ('device', ct.c_uint32), ('subsys', ct.c_uint32), ('rev', ct.c_uint32),
                ('video', ct.c_size_t), ('system', ct.c_size_t), ('shared', ct.c_size_t),
                ('luid', ct.c_ubyte * 8), ('flags', ct.c_uint32)]


def _method(obj, index, *args):
    table = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
    return ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *args)(table[index])


class _Query(ct.Structure):
    _fields_ = [('handle', ct.c_uint), ('type', ct.c_uint),
                ('data', ct.c_void_p), ('size', ct.c_uint)]


def _render_device(luid):
    """DXGI may report an indirect display under its host GPU's model name."""
    try:
        gdi = ct.WinDLL('gdi32.dll', winmode=0x800)
        record = (ct.c_uint * 3).from_buffer_copy(luid + bytes(4))
        if not gdi.D3DKMTOpenAdapterFromLuid(ct.byref(record)):
            handle = ct.c_uint(record[2])
            try:
                flags = ct.c_uint()
                query = _Query(handle.value, 15, ct.addressof(flags), ct.sizeof(flags))
                if not gdi.D3DKMTQueryAdapterInfo(ct.byref(query)):
                    # KMTQAITYPE_ADAPTERTYPE: RenderSupported, SoftwareDevice, IndirectDisplayDevice.
                    return bool(flags.value & 1) and not (flags.value & 0x44)
            finally:
                gdi.D3DKMTCloseAdapter(ct.byref(handle))
    except (OSError, AttributeError):
        pass
    return True  # DXGI/D3D12 checks still apply on drivers without this query.


def _enumerate():
    ptr = ct.c_void_p
    dxgi = ct.WinDLL('dxgi.dll', winmode=0x800)
    create = ct.WinDLL('d3d12.dll', winmode=0x800).D3D12CreateDevice
    create.argtypes = [ptr, ct.c_int, ptr, ptr]
    factory_id = UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le
    device_id = UUID('189819f1-1db6-4b57-be54-1821339b85f7').bytes_le
    factory = ptr()
    if dxgi.CreateDXGIFactory1(factory_id, ct.byref(factory)) < 0:
        return
    try:
        get = _method(factory, 12, ct.c_uint, ct.POINTER(ptr))  # EnumAdapters1
        for index in range(64):
            adapter = ptr()
            if get(factory, index, ct.byref(adapter)) < 0:
                break
            try:
                desc = _Desc()
                if _method(adapter, 10, ct.POINTER(_Desc))(adapter, ct.byref(desc)) < 0:
                    continue
                # Exclude remote adapters, software rasterizers and unsupported GPUs.
                if desc.flags & 3 or create(adapter, 0xb000, device_id, None) < 0:
                    continue
                if _render_device(bytes(desc.luid)):
                    yield Adapter(index, desc.description.strip(), desc.vendor, bytes(desc.luid))
            finally:
                _method(adapter, 2)(adapter)
    finally:
        _method(factory, 2)(factory)


@lru_cache(maxsize=1)
def adapters():
    if os.name != 'nt':
        return ()
    try:
        return tuple(_enumerate())
    except (OSError, ValueError, AttributeError):
        return ()


def options():
    return [dict(id=f'gpu:{n}', name=f'GPU {n} · {card.name}')
            for n, card in enumerate(adapters())] + [dict(id='cpu', name='CPU')]


def default_device():
    return 'gpu:0' if adapters() else 'cpu'


def selected(value):
    if value is None or value == '':
        return default_device()
    return value if isinstance(value, str) and value in {row['id'] for row in options()} else 'cpu'


def adapter_for(value):
    key = selected(value)
    return None if key == 'cpu' else adapters()[int(key[4:])]


def cuda_ordinal(adapter):
    """Never assume GPU n in a hybrid system is also CUDA device n."""
    if os.name != 'nt' or adapter.vendor != 0x10de:
        return None
    try:
        driver = ct.WinDLL('nvcuda.dll', winmode=0x800)
        count = ct.c_int()
        if driver.cuInit(0) or driver.cuDeviceGetCount(ct.byref(count)):
            return None
        for i in range(count.value):
            dev = ct.c_int()
            mask = ct.c_uint()
            luid = (ct.c_ubyte * 8)()
            if driver.cuDeviceGet(ct.byref(dev), i):
                continue
            if not driver.cuDeviceGetLuid(luid, ct.byref(mask), dev) and bytes(luid) == adapter.luid:
                return i
    except (OSError, AttributeError):
        pass
    return None

