"""Windows Core Audio. Only the default multimedia render endpoint is used."""
from ctypes import POINTER, c_float, c_int, c_uint, c_void_p
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, CoCreateInstance, CLSCTX_ALL


class EndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "client")),
        COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "client")),
        COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "count")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "db"), (["in"], c_void_p, "event")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "level"), (["in"], c_void_p, "event")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "db")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "level")),
    ]


class Device(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"),
                  (["in"], c_uint, "context"), (["in"], c_void_p, "params"),
                  (["out"], POINTER(POINTER(EndpointVolume)), "volume")),
    ]


class Enumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "flow"),
                  (["in"], c_uint, "mask"), (["out"], POINTER(c_void_p), "devices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "flow"),
                  (["in"], c_int, "role"), (["out"], POINTER(POINTER(Device)), "device")),
    ]


def volume(value=None):
    devices = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=Enumerator)
    device = devices.GetDefaultAudioEndpoint(0, 1)
    endpoint = device.Activate(EndpointVolume._iid_, CLSCTX_ALL, None)
    if value is not None:
        if not 0 <= int(value) <= 100:
            raise ValueError("Volume must be 0 to 100.")
        endpoint.SetMasterVolumeLevelScalar(int(value) / 100, None)
    return str(round(endpoint.GetMasterVolumeLevelScalar() * 100))
