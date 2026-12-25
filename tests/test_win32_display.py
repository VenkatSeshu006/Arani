from tools.win32_display import OUR_TAG, normalize_absolute, same_app


def test_win32_display_helpers():
    assert OUR_TAG == 0x05C7D1FE
    assert normalize_absolute(0, 0, 0, 0, 1920, 1080) == (0, 0)
    assert normalize_absolute(1919, 1079, 0, 0, 1920, 1080) == (65535, 65535)
    # Secondary monitor positioned left of primary (-1920..1920)
    ax, ay = normalize_absolute(-1920, 0, -1920, 0, 3840, 1080)
    assert ax == 0 and ay == 0
    assert same_app("Chrome", "Google Chrome") is True
    assert same_app("notepad.exe", "Notepad") is True
    assert same_app("Chrome", "Firefox") is False
