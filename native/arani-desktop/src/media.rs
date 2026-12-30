use super::*;
use windows::core::{PCWSTR, PROPVARIANT};
use windows::Win32::Media::MediaFoundation::*;
use windows_sys::Win32::{Graphics::GdiPlus::*, UI::Controls::Dialogs::*};

pub unsafe fn select(owner: HWND) -> Option<String> {
    let mut path = [0u16; 32768];
    let mut file: OPENFILENAMEW = zeroed();
    let filter=wide("Pictures and video\0*.bmp;*.png;*.jpg;*.jpeg;*.gif;*.tif;*.tiff;*.mp4;*.m4v;*.wmv;*.mov;*.avi\0");
    file.lStructSize = size_of::<OPENFILENAMEW>() as _;
    file.hwndOwner = owner;
    file.lpstrFilter = filter.as_ptr();
    file.lpstrFile = path.as_mut_ptr();
    file.nMaxFile = path.len() as _;
    file.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    if GetOpenFileNameW(&mut file) == 0 {
        return None;
    }
    Some(String::from_utf16_lossy(
        &path[..path.iter().position(|x| *x == 0)?],
    ))
}
pub fn supported(name: &str) -> bool {
    matches!(
        ext(name).as_str(),
        "bmp"
            | "png"
            | "jpg"
            | "jpeg"
            | "gif"
            | "tiff"
            | "tif"
            | "mp4"
            | "mov"
            | "m4v"
            | "wmv"
            | "avi"
    )
}
fn ext(name: &str) -> String {
    std::path::Path::new(name)
        .extension()
        .unwrap_or_default()
        .to_string_lossy()
        .to_ascii_lowercase()
}

pub enum Media {
    Photo(
        *mut GpImage,
        u32,
        u32,
        usize,
        std::cell::Cell<(i32, i32, HBITMAP)>,
    ),
    Movie(IMFPMediaPlayer),
}
impl Drop for Media {
    fn drop(&mut self) {
        unsafe {
            match self {
                Self::Photo(img, _, _, token, cached) => {
                    let (_, _, bmp) = cached.get();
                    if !bmp.is_null() {
                        DeleteObject(bmp);
                    }
                    GdipDisposeImage(*img);
                    GdiplusShutdown(*token);
                }
                Self::Movie(p) => {
                    let _ = p.Shutdown();
                }
            }
        }
    }
}
impl Media {
    pub unsafe fn load(name: &str, host: HWND) -> Result<Self, String> {
        if !supported(name) || !std::path::Path::new(name).is_file() || name.starts_with("\\\\") {
            return Err("Choose a supported local file.".into());
        }
        let path = wide(name);
        if matches!(ext(name).as_str(), "mp4" | "mov" | "m4v" | "wmv" | "avi") {
            let mut player = None;
            MFPCreateMediaPlayer(
                PCWSTR(path.as_ptr()),
                true,
                MFP_CREATION_OPTIONS(0),
                None,
                windows::Win32::Foundation::HWND(host),
                Some(&mut player),
            )
            .map_err(|e| format!("Windows could not play this video: {e}"))?;
            return player.map(Self::Movie).ok_or("No player available".into());
        }
        let mut token = 0;
        let mut init: GdiplusStartupInput = zeroed();
        init.GdiplusVersion = 1;
        if GdiplusStartup(&mut token, &init, null_mut()) != 0 {
            return Err("Image services unavailable".into());
        }
        let mut image = null_mut();
        let (mut w, mut h) = (0, 0);
        if GdipLoadImageFromFile(path.as_ptr(), &mut image) != 0
            || GdipGetImageWidth(image, &mut w) != 0
            || GdipGetImageHeight(image, &mut h) != 0
            || w == 0
            || h == 0
            || u64::from(w) * u64::from(h) > 64000000
        {
            if !image.is_null() {
                GdipDisposeImage(image);
            }
            GdiplusShutdown(token);
            return Err("Unreadable image or more than 64 megapixels.".into());
        }
        Result::Ok(Self::Photo(image, w, h, token, std::cell::Cell::new((0, 0, null_mut()))))
    }
    pub unsafe fn status(&self) -> String {
        match self {
            Self::Photo(_, width, height, _, _) => format!("{width} × {height}   •   FIT TO VIEW"),
            Self::Movie(p) => {
                let time = |v: windows::core::Result<PROPVARIANT>| {
                    v.ok()
                        .and_then(|n| i64::try_from(&n).ok())
                        .map(|t| {
                            let s = t / 10_000_000;
                            format!("{:02}:{:02}", s / 60, s % 60)
                        })
                        .unwrap_or_else(|| "--:--".into())
                };
                let state = match p.GetState() {
                    Result::Ok(MFP_MEDIAPLAYER_STATE_PLAYING) => "PLAYING",
                    Result::Ok(MFP_MEDIAPLAYER_STATE_PAUSED) => "PAUSED",
                    _ => "STOPPED",
                };
                format!(
                    "{}   •   {}  /  {}   •   {}",
                    state,
                    time(p.GetPosition(&MFP_POSITIONTYPE_100NS)),
                    time(p.GetDuration(&MFP_POSITIONTYPE_100NS)),
                    if p.GetMute().is_ok_and(|b| b.as_bool()) {
                        "MUTED"
                    } else {
                        "SOUND ON"
                    }
                )
            }
        }
    }
    pub unsafe fn paint(&self, c: &Canvas) {
        if let Self::Photo(image, w, h, _, cached) = self {
            let scale = (c.x(584) as f64 / *w as f64).min(c.y(472) as f64 / *h as f64);
            let width = ((*w as f64 * scale) as i32).max(1);
            let height = ((*h as f64 * scale) as i32).max(1);
            let (mut cw, mut ch, mut bmp) = cached.get();
            if bmp.is_null() || cw != width || ch != height {
                if !bmp.is_null() {
                    DeleteObject(bmp);
                }
                let mem = CreateCompatibleDC(c.dc);
                bmp = CreateCompatibleBitmap(c.dc, width, height);
                let old = SelectObject(mem, bmp);
                SetDCBrushColor(mem, rgb(PANEL));
                FillRect(mem, &RECT { left: 0, top: 0, right: width, bottom: height }, GetStockObject(DC_BRUSH));
                let mut g = null_mut();
                if GdipCreateFromHDC(mem, &mut g) == 0 {
                    GdipDrawImageRectI(g, *image, 0, 0, width, height);
                    GdipDeleteGraphics(g);
                }
                SelectObject(mem, old);
                DeleteDC(mem);
                cw = width;
                ch = height;
                cached.set((cw, ch, bmp));
            }
            let mem = CreateCompatibleDC(c.dc);
            let old = SelectObject(mem, bmp);
            BitBlt(
                c.dc,
                c.x(640) - width / 2,
                c.y(392) - height / 2,
                width,
                height,
                mem,
                0,
                0,
                SRCCOPY,
            );
            SelectObject(mem, old);
            DeleteDC(mem);
        }
    }
    pub unsafe fn control(&self, index: usize) -> windows::core::Result<()> {
        if let Self::Movie(p) = self {
            match index {
                1 => {
                    if p.GetState()? == MFP_MEDIAPLAYER_STATE_PLAYING {
                        p.Pause()?
                    } else {
                        p.Play()?
                    }
                }
                2 | 3 => {
                    let pos = i64::try_from(&p.GetPosition(&MFP_POSITIONTYPE_100NS)?)?;
                    let duration = i64::try_from(&p.GetDuration(&MFP_POSITIONTYPE_100NS)?)?;
                    let target = (pos + if index == 2 { -100000000 } else { 100000000 })
                        .clamp(0, (duration - 1).max(0));
                    p.SetPosition(&MFP_POSITIONTYPE_100NS, &PROPVARIANT::from(target))?;
                }
                4 => p.SetMute(!p.GetMute()?.as_bool())?,
                _ => {}
            }
        }
        Result::Ok(())
    }
}
