#![windows_subsystem = "windows"]
mod api;
mod audio;
mod deck;
mod hud;
mod media;
mod metrics;
use api::{Command, Event};
use hud::*;
use std::{
    cell::Cell,
    collections::VecDeque,
    mem::{size_of, zeroed},
    ptr::{null, null_mut},
    sync::mpsc,
};
use windows_sys::Win32::{
    Foundation::*,
    Graphics::Gdi::*,
    System::SystemInformation::*,
    UI::{Controls::*, HiDpi::*, Input::KeyboardAndMouse::*, Shell::*, WindowsAndMessaging::*},
};
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
unsafe fn font(size: i32, mono: bool) -> HFONT {
    CreateFontW(
        -size,
        0,
        0,
        0,
        400,
        0,
        0,
        0,
        DEFAULT_CHARSET as _,
        0,
        0,
        CLEARTYPE_QUALITY as _,
        0,
        wide(if mono { "Cascadia Mono" } else { "Bahnschrift" }).as_ptr(),
    )
}
struct App {
    metrics: metrics::Metrics,
    model: String,
    status: String,
    tasks: Vec<String>,
    face: bool,
    online: bool,
    busy: bool,

    gaze: (f32, f32),
    mouth: f32,
    echo_guard: bool,
    input_idx: usize,
    output_idx: usize,
    slide: i32,
    sheet: &'static str,
    media: Option<media::Media>,
    audio_tx: mpsc::Sender<f32>,
    audio_rx: mpsc::Receiver<f32>,
    accent: u32,
    boot: f32,
    ripple: f32,
    sfx: bool,
    gauge_disp: [f32; 4],
    wave_peaks: [f32; 111],
    hovered_id: i32,
    last_tick: u64,
    chat: Chat,
    comm_flash: f32,
    fade_alpha: f32,
    input_focused: bool,
}

const MAX_CARDS: usize = 200;
const MAX_TEXT_UNITS: usize = 1024 * 1024;
const CARD_GAP: i32 = 10;

struct Card {
    tag: &'static str,
    text: Box<[u16]>,
    height: Cell<i32>,
}

#[derive(Default)]
struct Chat {
    cards: VecDeque<Card>,
    units: usize,
    measured_width: Cell<i32>,
    total_height: Cell<i32>,
    max_scroll: Cell<i32>,
    scroll: Cell<i32>,
}

impl Chat {
    fn push(&mut self, tag: &'static str, text: String) {
        let text = text.replace('\0', "").replace("\r\n", "\n");
        if text.trim().is_empty() {
            return;
        }
        // Store only the native drawing representation, including its terminator.
        let mut body: Vec<_> = text.encode_utf16().take(MAX_TEXT_UNITS).collect();
        if body.len() == MAX_TEXT_UNITS {
            let suffix = wide("\n[Display truncated]");
            body.truncate(MAX_TEXT_UNITS - suffix.len());
            if matches!(body.last(), Some(0xd800..=0xdbff)) {
                body.pop();
            }
            body.extend(suffix);
        } else {
            body.push(0);
        }
        while self.cards.len() >= MAX_CARDS || self.units + body.len() > MAX_TEXT_UNITS {
            self.units -= self.cards.pop_front().unwrap().text.len();
        }
        self.units += body.len();
        self.cards.push_back(Card {
            tag,
            text: body.into_boxed_slice(),
            height: Cell::new(0),
        });
        self.total_height.set(0);
        self.max_scroll.set(0);
        self.scroll.set(0);
    }

    fn scroll_by(&self, delta: i32) {
        self.scroll.set(self.scroll.get().saturating_add(delta).clamp(0, self.max_scroll.get()));
    }

    fn layout(&self, width: i32, view_height: i32, mut measure: impl FnMut(&Card) -> i32) -> i32 {
        let resized = self.measured_width.replace(width) != width;
        if resized || self.total_height.get() == 0 {
            let mut total = 0;
            for card in &self.cards {
                if resized || card.height.get() == 0 {
                    card.height.set(measure(card));
                }
                total += card.height.get() + CARD_GAP;
            }
            self.total_height.set(total);
        }
        let total = self.total_height.get();
        self.max_scroll.set((total - view_height).max(0));
        self.scroll_by(0);
        total
    }

    fn notice(&mut self, text: impl Into<String>) {
        self.push("SYSTEM", text.into());
    }

    fn restore(&mut self, prompt: String, reply: Option<(String, String)>) {
        self.push("YOU", prompt);
        if let Some((status, text)) = reply {
            self.reply(&status, text);
        }
    }

    fn reply(&mut self, status: &str, text: String) {
        let tag = match status {
            "completed" => "ARANI · COMPLETED",
            "cancelled" => "ARANI · CANCELLED",
            "failed" => "ARANI · FAILED",
            _ => "ARANI",
        };
        if status == "failed" {
            // Keep filenames, identifiers and indentation in diagnostic output.
            self.push(tag, text);
            return;
        }
        let body = text.lines().map(|line| {
            let tr = line.trim();
            if let Some(b) = tr.strip_prefix("* ").or_else(|| tr.strip_prefix("- ")) {
                format!("• {b}")
            } else {
                tr.to_string()
            }
        }).collect::<Vec<_>>().join("\n")
          .replace("**", "").replace("__", "").replace('`', "");
        self.push(tag, body);
    }

    fn approval(&mut self, details: &str) -> bool {
        self.notice(format!("GATEWAY APPROVAL\n{details}"));
        if details.len() > 1800 {
            self.notice("Approval pending. Open Arani in your browser to review this long request.");
            return false;
        }
        true
    }
}

unsafe fn layout(hwnd: HWND) {
    let mut r = zeroed();
    GetClientRect(hwnd, &mut r);
    let c = Canvas {
        dc: null_mut(),
        w: r.right,
        h: r.bottom,
    };
    for (id, x, y, w, h) in [
        (2, 985, 659, 382, 77),
        (3, 985, 749, 183, 36),
        (4, 1183, 749, 184, 36),
        (5, 908, 20, 106, 34),
        (6, 1024, 20, 92, 34),
        (7, 780, 20, 118, 34),
        (90, 1268, 19, 36, 34),
        (91, 1308, 19, 36, 34),
        (92, 1348, 19, 36, 34),
    ] {
        let child = GetDlgItem(hwnd, id);
        if !child.is_null() {
            MoveWindow(child, c.x(x), c.y(y), c.x(w), c.y(h), 1);
        }
    }
}
unsafe extern "system" fn proc(hwnd: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    match msg {
        WM_GETMINMAXINFO => {
            (*(l as *mut MINMAXINFO)).ptMinTrackSize = POINT { x: 960, y: 620 };
            0
        }
        WM_SIZE => {
            if w != SIZE_MINIMIZED as usize {
                layout(hwnd);
            }
            0
        }
        WM_NCCALCSIZE if w != 0 => 0,
        WM_NCHITTEST => {
            let mut r = zeroed();
            GetWindowRect(hwnd, &mut r);
            let px = (l & 0xffff) as i16 as i32;
            let py = ((l >> 16) & 0xffff) as i16 as i32;
            let b = 6;
            let left = px < r.left + b;
            let right = px >= r.right - b;
            let top = py < r.top + b;
            let bottom = py >= r.bottom - b;
            if top && left {
                HTTOPLEFT as _
            } else if top && right {
                HTTOPRIGHT as _
            } else if bottom && left {
                HTBOTTOMLEFT as _
            } else if bottom && right {
                HTBOTTOMRIGHT as _
            } else if left {
                HTLEFT as _
            } else if right {
                HTRIGHT as _
            } else if top {
                HTTOP as _
            } else if bottom {
                HTBOTTOM as _
            } else {
                let mut client = zeroed();
                GetClientRect(hwnd, &mut client);
                let drag_h = 73 * client.bottom / 850;
                if py - r.top < drag_h {
                    HTCAPTION as _
                } else {
                    HTCLIENT as _
                }
            }
        }
        WM_COMMAND if (w >> 16) == BN_CLICKED as usize && ((3..=44).contains(&w) || (90..=92).contains(&w)) => {
            PostMessageW(hwnd, WM_APP, w, 0);
            0
        }
        WM_ERASEBKGND => 1,
        WM_DRAWITEM => {
            let d = &*(l as *const DRAWITEMSTRUCT);
            let dc = d.hDC;
            let selected = !GetPropW(d.hwndItem, wide("AraniSelected").as_ptr()).is_null();
            let hovered = !GetPropW(d.hwndItem, wide("AraniHover").as_ptr()).is_null();
            let pressed = d.itemState & ODS_SELECTED != 0;
            let tile = GetPropW(d.hwndItem, wide("AraniTarget").as_ptr());
            let is_accent = d.CtlID == 4;
            let is_primary = d.CtlID == 3;
            let is_win_btn = (90..=92).contains(&d.CtlID);
            let is_close = d.CtlID == 92;
            let accent = if is_close && hovered {
                0xff5252
            } else if is_accent {
                0xffb547
            } else {
                0x00d4ff
            };
            let bg = if is_close && pressed {
                0x8b1f24
            } else if is_close && hovered {
                0xb82d32
            } else if pressed {
                0x004462
            } else if selected {
                0x003349
            } else if hovered {
                0x032b3e
            } else if is_win_btn {
                BG
            } else if is_primary {
                0x001f2e
            } else {
                0x011621
            };
            SetDCBrushColor(dc, rgb(bg));
            FillRect(dc, &d.rcItem, GetStockObject(DC_BRUSH));
            if !is_win_btn {
                let old_pen = SelectObject(dc, GetStockObject(DC_PEN));
                SetDCPenColor(dc, rgb(if selected || is_primary || hovered { accent } else { 0x0d3347 }));
                let old_br = SelectObject(dc, GetStockObject(NULL_BRUSH));
                Rectangle(dc, d.rcItem.left, d.rcItem.top, d.rcItem.right, d.rcItem.bottom);
                SelectObject(dc, old_br);
                SelectObject(dc, old_pen);
                let bar_w = if hovered || pressed {
                    4
                } else if is_primary || is_accent || selected {
                    3
                } else {
                    2
                };
                SetDCBrushColor(dc, rgb(if hovered || pressed { 0x8ffcff } else { accent }));
                FillRect(
                    dc,
                    &RECT {
                        left: d.rcItem.left,
                        top: d.rcItem.top,
                        right: d.rcItem.left + bar_w,
                        bottom: d.rcItem.bottom,
                    },
                    GetStockObject(DC_BRUSH),
                );
            }
            if !is_win_btn && (selected || hovered) {
                SetDCBrushColor(dc, rgb(if selected { accent } else { dim_rgb(accent, 0.7) }));
                FillRect(
                    dc,
                    &RECT {
                        left: d.rcItem.left + 3,
                        top: d.rcItem.bottom - 2,
                        right: d.rcItem.right,
                        bottom: d.rcItem.bottom,
                    },
                    GetStockObject(DC_BRUSH),
                );
            }
            SetBkMode(dc, TRANSPARENT as i32);
            SetTextColor(dc, rgb(if is_accent { 0xffb547 } else if selected || is_primary || hovered || pressed { 0xe5ffff } else { 0x8ffcff }));
            let mut buf = [0; 64];
            GetWindowTextW(d.hwndItem, buf.as_mut_ptr(), 64);
            let mut bounds = d.rcItem;
            let mut align = DT_CENTER;
            if !tile.is_null() && IsWindow(tile) != 0 {
                let mut icon = GetClassLongPtrW(tile, GCLP_HICONSM) as HICON;
                if icon.is_null() {
                    icon = GetClassLongPtrW(tile, GCLP_HICON) as HICON;
                }
                if icon.is_null() {
                    icon = LoadIconW(null_mut(), IDI_APPLICATION);
                }
                let side = (bounds.bottom - 4).clamp(10, 20);
                DrawIconEx(
                    dc,
                    5,
                    (bounds.bottom - side) / 2,
                    icon,
                    side,
                    side,
                    0,
                    null_mut(),
                    DI_NORMAL,
                );
                bounds.left += side + 12;
                align = DT_LEFT;
            }
            let fsz = if bounds.right - bounds.left < 90 { 12 } else { 14 };
            thread_local! {
                static BTN_FONTS: std::cell::RefCell<std::collections::HashMap<i32, HFONT>> =
                    std::cell::RefCell::new(std::collections::HashMap::new());
            }
            let f = BTN_FONTS.with(|cache| {
                let mut map = cache.borrow_mut();
                *map.entry(fsz).or_insert_with(|| font(fsz, true))
            });
            let old = SelectObject(dc, f);
            DrawTextW(
                dc,
                buf.as_mut_ptr(),
                -1,
                &mut bounds,
                DT_SINGLELINE | DT_VCENTER | align | DT_END_ELLIPSIS | DT_NOPREFIX,
            );
            SelectObject(dc, old);
            if d.itemState & ODS_FOCUS != 0 {
                DrawFocusRect(dc, &d.rcItem);
            }
            1
        }
        WM_CTLCOLORSTATIC | WM_CTLCOLOREDIT => {
            let dc = w as HDC;
            let col = rgb(if msg == WM_CTLCOLOREDIT {
                0x03212f
            } else {
                PANEL
            });
            SetBkColor(dc, col);
            SetDCBrushColor(dc, col);
            SetTextColor(dc, rgb(0xb7f6fc));
            GetStockObject(DC_BRUSH) as _
        }
        WM_PAINT => {
            let mut ps = zeroed();
            let dc = BeginPaint(hwnd, &mut ps);
            let p = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const App;
            if !p.is_null() {
                let mut r = zeroed();
                GetClientRect(hwnd, &mut r);
                let mem = CreateCompatibleDC(dc);
                let bmp = CreateCompatibleBitmap(dc, r.right, r.bottom);
                let old = SelectObject(mem, bmp);
                let c = Canvas {
                    dc: mem,
                    w: r.right,
                    h: r.bottom,
                };
                c.draw(&*p);
                BitBlt(dc, 0, 0, r.right, r.bottom, mem, 0, 0, SRCCOPY);
                SelectObject(mem, old);
                DeleteObject(bmp);
                DeleteDC(mem);
            }
            EndPaint(hwnd, &ps);
            0
        }
        WM_DESTROY => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w, l),
    }
}
unsafe fn drop_file(
    h: HDROP,
    input: HWND,
    drafts: &mpsc::Sender<String>,
    deck: &mut deck::Deck,
    app: &mut App,
) {
    let mut buf = vec![0; 32768];
    let n = DragQueryFileW(h, 0, buf.as_mut_ptr(), buf.len() as u32);
    DragFinish(h);
    let name = String::from_utf16_lossy(&buf[..n as usize]);
    if media::supported(&name) {
        deck.file(name, app);
        return;
    }
    if GetWindowTextLengthW(input) > 0 {
        app.chat.notice("Clear your draft before loading a file.");
        return;
    }
    let path = std::path::Path::new(&name);
    if matches!(
        path.extension()
            .and_then(|x| x.to_str())
            .map(str::to_lowercase)
            .as_deref(),
        Some("docx" | "pdf" | "pptx")
    ) {
        local(format!("/document {name}"), drafts.clone());
        return;
    }
    if matches!(
        path.extension()
            .and_then(|s| s.to_str())
            .map(str::to_lowercase)
            .as_deref(),
        Some(
            "txt"
                | "md"
                | "csv"
                | "json"
                | "log"
                | "rs"
                | "py"
                | "toml"
                | "yaml"
                | "xml"
                | "ts"
                | "html"
        )
    ) && path
        .metadata()
        .is_ok_and(|m| m.is_file() && m.len() <= 24000)
    {
        if let Ok(text) = std::fs::read_to_string(path) {
            if !text.contains('\0') {
                SetWindowTextW(
                    input,
                    wide(
                        &format!("File content for review:\r\n{}", text)
                            .replace("\r\n", "\n")
                            .replace('\n', "\r\n"),
                    )
                    .as_ptr(),
                );
                SetFocus(input);
                return;
            }
        }
    }
    app.chat.notice("Use a UTF-8 text, code or data file up to 24 KB.");
}
unsafe fn show_document(input: HWND, chat: &mut Chat, doc: &str) {
    if GetWindowTextLengthW(input) > 0
        || doc.starts_with("Local command failed")
        || doc.starts_with("Local controls unavailable")
    {
        chat.notice(doc);
    } else {
        SetWindowTextW(
            input,
            wide(&format!("Document content for review:\r\n{doc}")).as_ptr(),
        );
        SetFocus(input);
    }
}

fn local(command: String, output: mpsc::Sender<String>) {
    std::thread::spawn(move || {
        use std::os::windows::process::CommandExt;
        let Some(root) = std::env::current_exe()
            .ok()
            .and_then(|path| path.ancestors().nth(5).map(std::path::Path::to_path_buf))
        else {
            return;
        };
        let result = std::process::Command::new(root.join(r".venv\Scripts\python.exe"))
            .current_dir(root)
            .args(["-B", "-X", "utf8", "-m", "tools.desktop_actions", &command])
            .creation_flags(0x08000000)
            .output();
        let message = match result {
            Ok(r) if r.status.success() => String::from_utf8_lossy(&r.stdout).trim().to_owned(),
            _ => "Local controls unavailable. Use Start-Arani-Desktop.ps1.".into(),
        };
        if !message.is_empty() {
            let _ = output.send(message);
        }
    });
}

fn main() {
    unsafe {
        let _com = windows::Win32::System::Com::CoInitializeEx(
            None,
            windows::Win32::System::Com::COINIT_APARTMENTTHREADED,
        );
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        let class = wide("AraniNativeHUD");
        let mut wc: WNDCLASSW = zeroed();
        wc.style = CS_HREDRAW | CS_VREDRAW;
        wc.lpfnWndProc = Some(proc);
        wc.lpszClassName = class.as_ptr();
        wc.hCursor = LoadCursorW(null_mut(), IDC_ARROW);
        RegisterClassW(&wc);
        let mut area: RECT = zeroed();
        SystemParametersInfoW(SPI_GETWORKAREA, 0, &mut area as *mut RECT as _, 0);
        let w = (area.right - area.left - 40).min(1450).max(960);
        let h = (area.bottom - area.top - 40).min(920).max(620);
        let hwnd = CreateWindowExW(
            WS_EX_ACCEPTFILES | WS_EX_LAYERED,
            class.as_ptr(),
            wide("Arani Desktop").as_ptr(),
            WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
            (area.right + area.left - w) / 2,
            (area.bottom + area.top - h) / 2,
            w,
            h,
            null_mut(),
            null_mut(),
            null_mut(),
            null(),
        );
        if hwnd.is_null() {
            return;
        }
        windows_sys::Win32::Graphics::Dwm::DwmSetWindowAttribute(
            hwnd,
            20,
            (&1i32 as *const i32).cast(),
            4,
        );
        let (gpu_tx, gpu_rx) = mpsc::channel();
        let (audio_tx, audio_rx) = mpsc::channel();
        std::thread::spawn(move || metrics::gpu_samples(gpu_tx));
        let mut app = Box::new(App {
            metrics: Default::default(),
            model: "--".into(),
            status: "CONNECTING".into(),
            tasks: vec![],
            face: true,
            online: false,
            busy: false,

            gaze: (0., 0.),
            mouth: 0.0,
            echo_guard: true,
            input_idx: 0,
            output_idx: 0,
            slide: 0,
            sheet: "",
            media: None,
            audio_tx,
            audio_rx,
            accent: 0x00d4ff,
            boot: 0.0,
            ripple: 1.0,
            sfx: audio::sound_enabled(),
            gauge_disp: [0.0; 4],
            wave_peaks: [2.0; 111],
            hovered_id: 0,
            last_tick: GetTickCount64(),
            chat: Chat::default(),
            comm_flash: 0.0,
            fade_alpha: 0.0,
            input_focused: true,
        });
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, (&raw const *app) as _);
        let f = font((h / 53).clamp(14, 18), false);
        let child = |id: i32, title: &str, style: u32| {
            let h = CreateWindowExW(
                0,
                wide(if id < 3 || matches!(id, 31 | 32) {
                    "EDIT"
                } else {
                    "BUTTON"
                })
                .as_ptr(),
                wide(title).as_ptr(),
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | style,
                0,
                0,
                0,
                0,
                hwnd,
                id as HMENU,
                null_mut(),
                null(),
            );
            SendMessageW(h, WM_SETFONT, f as usize, 0);
            h
        };
        let input = child(
            2,
            "",
            (ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN) as u32,
        );
        SendMessageW(input, EM_SETLIMITTEXT, 48000, 0);
        for (i, name) in ["SEND  >", "INTERRUPT", "HUD MODE", "REFRESH", "CONTROLS"]
            .iter()
            .enumerate()
        {
            child(i as i32 + 3, name, BS_OWNERDRAW as u32);
        }
        child(90, "—", BS_OWNERDRAW as u32);
        child(91, "□", BS_OWNERDRAW as u32);
        child(92, "×", BS_OWNERDRAW as u32);
        let mut deck = deck::Deck::new(hwnd, child);
        deck.position(&app);
        layout(hwnd);
        let (drafts, documents) = mpsc::channel();
        let (out, notices) = mpsc::channel();
        let mut current = None::<String>;
        let has_rules = || {
            std::env::current_exe().ok().is_some_and(|path| {
                path.ancestors()
                    .nth(5)
                    .is_some_and(|p| p.join("data/native-controls.db").is_file())
            })
        };
        if has_rules() {
            local("/startup".into(), out.clone());
        }
        let mut last_check = GetTickCount64();
        let (tx, commands) = mpsc::channel();
        let (events, rx) = mpsc::channel();
        std::thread::spawn(move || api::worker(commands, events));
        let mut restore: Option<RECT> = None;
        app.metrics.update();
        let _ = RegisterHotKey(hwnd, 1, MOD_CONTROL | MOD_ALT, VK_SPACE as u32);
        SetLayeredWindowAttributes(hwnd, 0, 0, LWA_ALPHA);
        app.chat.notice("Ready for text commands. Shift + Enter inserts a new line.\nCtrl + Alt + Space summons or hides Arani.");
        ShowWindow(hwnd, SW_SHOW);
        SetFocus(input);
        audio::play_cue(audio::Cue::Boot, app.sfx);
        SetTimer(hwnd, 1, 30, None);
        let mut msg = zeroed();
        let mut last = GetTickCount64();
        let mut last_paint = last;
        let mut error = String::new();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            let key = msg.wParam as u16;
            if msg.message == WM_HOTKEY && msg.wParam == 1 {
                if IsWindowVisible(hwnd) != 0 && IsIconic(hwnd) == 0 {
                    ShowWindow(hwnd, SW_HIDE);
                } else {
                    ShowWindow(hwnd, SW_SHOW);
                    SetForegroundWindow(hwnd);
                    app.fade_alpha = 0.25;
                }
                continue;
            }
            if msg.message == WM_MOUSEWHEEL {
                let mut pt = zeroed();
                let mut cr = zeroed();
                if GetCursorPos(&mut pt) != 0
                    && ScreenToClient(hwnd, &mut pt) != 0
                    && GetClientRect(hwnd, &mut cr) != 0
                {
                    let c = Canvas { dc: null_mut(), w: cr.right, h: cr.bottom };
                    if pt.x >= c.x(969) && pt.x <= c.x(1384) && pt.y >= c.y(88) && pt.y <= c.y(576) {
                        let delta = ((msg.wParam >> 16) as i16) as i32;
                        app.chat.scroll_by(delta / 3);
                        InvalidateRect(hwnd, null(), 0);
                        continue;
                    }
                }
            }
            if msg.message == WM_KEYDOWN && key == VK_ESCAPE && !app.sheet.is_empty() {
                deck.open(0, &mut app);
                continue;
            }
            if msg.message == WM_KEYDOWN && key == VK_F11 {
                if let Some(r) = restore.take() {
                    SetWindowLongW(
                        hwnd,
                        GWL_STYLE,
                        (WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN | WS_VISIBLE) as _,
                    );
                    SetWindowPos(
                        hwnd,
                        null_mut(),
                        r.left,
                        r.top,
                        r.right - r.left,
                        r.bottom - r.top,
                        SWP_FRAMECHANGED | SWP_NOZORDER,
                    );
                } else {
                    let mut rect = zeroed();
                    GetWindowRect(hwnd, &mut rect);
                    restore = Some(rect);
                    let mut mi: MONITORINFO = zeroed();
                    mi.cbSize = size_of::<MONITORINFO>() as u32;
                    GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &mut mi);
                    let r = mi.rcMonitor;
                    SetWindowLongW(
                        hwnd,
                        GWL_STYLE,
                        (WS_POPUP | WS_CLIPCHILDREN | WS_VISIBLE) as _,
                    );
                    SetWindowPos(
                        hwnd,
                        null_mut(),
                        r.left,
                        r.top,
                        r.right - r.left,
                        r.bottom - r.top,
                        SWP_FRAMECHANGED | SWP_NOZORDER,
                    );
                }
                continue;
            }
            if msg.message == WM_KEYDOWN && key == VK_RETURN && GetFocus() != input {
                let target = GetFocus();
                if !target.is_null()
                    && GetParent(target) == hwnd
                    && matches!(GetDlgCtrlID(target),3..=7|10..=17|20..=23|30|34..=44)
                {
                    SendMessageW(target, BM_CLICK, 0, 0);
                    continue;
                }
            }
            if msg.message == WM_KEYDOWN && key == VK_TAB {
                SetFocus(GetNextDlgTabItem(
                    hwnd,
                    GetFocus(),
                    (GetKeyState(VK_SHIFT as i32) < 0) as _,
                ));
                continue;
            }
            if msg.message == WM_KEYDOWN
                && key == VK_RETURN
                && GetFocus() == input
                && GetKeyState(VK_SHIFT as i32) >= 0
            {
                msg.message = WM_APP;
                msg.wParam = 3
            }
            match msg.message {
                WM_DROPFILES => drop_file(
                    msg.wParam as _,
                    input,
                    &drafts,
                    &mut deck,
                    &mut app,
                ),
                WM_APP => {
                    match msg.wParam {
                        3 => {
                            let mut buf = vec![0; 48001];
                            let n = GetWindowTextW(input, buf.as_mut_ptr(), 48001);
                            let text = String::from_utf16_lossy(&buf[..n as usize])
                                .trim()
                                .to_owned();
                            if !text.is_empty() {
                                if text.starts_with('/') && !text.contains(['\r', '\n']) {
                                    if text.starts_with("/steer ") {
                                        if let Some(id) = &current {
                                            let _ = tx.send(Command::Steer(
                                                id.clone(),
                                                text[7..].to_string(),
                                            ));
                                        } else {
                                            app.chat.notice("No running agent task.");
                                            continue;
                                        }
                                    } else {
                                        let read_only = matches!(
                                            text.split_whitespace().next(),
                                            Some(
                                                "/models"
                                                    | "/help"
                                                    | "/history"
                                                    | "/routines"
                                                    | "/topics"
                                                    | "/apps"
                                                    | "/brief"
                                                    | "/preview"
                                            )
                                        );
                                        if !read_only
                                            && MessageBoxW(
                                                hwnd,
                                                wide(&text).as_ptr(),
                                                wide("Run this local command?").as_ptr(),
                                                MB_YESNO | MB_DEFBUTTON2 | MB_ICONQUESTION,
                                            ) != IDYES
                                        {
                                            continue;
                                        }
                                        local(text, out.clone());
                                    }
                                    SetWindowTextW(input, wide("").as_ptr());
                                    continue;
                                }
                                if app.busy {
                                    app.chat.notice(
                                        "Use /steer followed by instructions during an agent task.",
                                    );
                                    continue;
                                }
                                if !app.online {
                                    app.chat.notice(
                                        "Gateway offline. Start the backend and select Refresh.",
                                    );
                                    continue;
                                }
                                app.chat.push("YOU", text.clone());
                                app.comm_flash = 0.6;
                                SetWindowTextW(input, wide("").as_ptr());
                                SetFocus(input);
                                app.busy = true;
                                app.ripple = 0.0;
                                audio::play_cue(audio::Cue::Start, app.sfx);
                                app.status = "SUBMITTING".into();
                                let _ = tx.send(Command::Send(text));
                            }
                        }
                        4 if app.busy => {
                            let _ = tx.send(Command::Cancel);
                            app.status = "STOPPING".into();
                        }
                        7 | 10..=44 => {
                            deck.click(msg.wParam, &mut app, &tx);
                            audio::play_cue(audio::Cue::Click, app.sfx);
                        }
                        5 => {
                            audio::play_cue(audio::Cue::Click, app.sfx);
                            app.face = !app.face;
                        }
                        90 => {
                            ShowWindow(hwnd, SW_MINIMIZE);
                        }
                        91 => {
                            if IsZoomed(hwnd) != 0 {
                                ShowWindow(hwnd, SW_RESTORE);
                            } else {
                                ShowWindow(hwnd, SW_MAXIMIZE);
                            }
                        }
                        92 => {
                            PostMessageW(hwnd, WM_CLOSE, 0, 0);
                        }
                        6 => {
                            let _ = tx.send(Command::Refresh);
                        }
                        _ => {}
                    }
                    InvalidateRect(hwnd, null(), 0);
                }
                WM_TIMER => {
                    let now = GetTickCount64();
                    let dt = ((now.saturating_sub(app.last_tick)) as f32 / 1000.0).clamp(0.01, 0.25);
                    app.last_tick = now;
                    let mut dirty = app.busy || app.slide != 0 || app.mouth > 0.01 || app.boot < 1.0 || app.ripple < 1.0 || now - last_paint >= 110;
                    if app.fade_alpha < 1.0 {
                        app.fade_alpha = (app.fade_alpha + dt / 0.18).min(1.0);
                        SetLayeredWindowAttributes(hwnd, 0, (app.fade_alpha * 255.0).round() as u8, LWA_ALPHA);
                        dirty = true;
                    }
                    if app.comm_flash > 0.0 {
                        app.comm_flash = (app.comm_flash - dt * 2.2).max(0.0);
                        dirty = true;
                    }
                    app.input_focused = GetFocus() == input;
                    if app.boot < 1.0 {
                        app.boot = (app.boot + dt / 1.4).min(1.0);
                        if app.boot >= 1.0 {
                            app.ripple = 0.0;
                        }
                        dirty = true;
                    }
                    if app.ripple < 1.0 {
                        app.ripple = (app.ripple + dt / 0.85).min(1.0);
                        dirty = true;
                    }
                    // Smooth reactive accent palette (Cyan standby / Emerald listening / Amber busy / Coral alert).
                    let target_accent = if app.mouth > 0.04 {
                        0x00ffaa
                    } else if app.busy {
                        0xffb547
                    } else if !app.online {
                        0xff6b4a
                    } else {
                        0x00d4ff
                    };
                    if app.accent != target_accent {
                        app.accent = lerp_rgb(app.accent, target_accent, (dt * 6.0).min(1.0));
                        dirty = true;
                    }
                    // Smoothly ease circular gauge values toward live telemetry.
                    for i in 0..4 {
                        let target = app.metrics.gauges[i].unwrap_or(0) as f32;
                        let diff = target - app.gauge_disp[i];
                        if diff.abs() > 0.15 {
                            app.gauge_disp[i] += diff * (dt * 7.0).min(1.0);
                            dirty = true;
                        } else {
                            app.gauge_disp[i] = target;
                        }
                    }
                    // Track button hover micro-states cleanly without subclassing 40 child HWNDs.
                    let mut pt = zeroed();
                    let new_hover = if GetCursorPos(&mut pt) != 0 {
                        let under = WindowFromPoint(pt);
                        if !under.is_null() && GetParent(under) == hwnd {
                            let id = GetDlgCtrlID(under);
                            if (3..=44).contains(&id) || (90..=92).contains(&id) { id } else { 0 }
                        } else {
                            0
                        }
                    } else {
                        0
                    };
                    if new_hover != app.hovered_id {
                        let prop = wide("AraniHover");
                        if app.hovered_id != 0 {
                            let old_h = GetDlgItem(hwnd, app.hovered_id);
                            if !old_h.is_null() {
                                RemovePropW(old_h, prop.as_ptr());
                                InvalidateRect(old_h, null(), 0);
                            }
                        }
                        if new_hover != 0 {
                            let new_h = GetDlgItem(hwnd, new_hover);
                            if !new_h.is_null() {
                                SetPropW(new_h, prop.as_ptr(), hwnd);
                                InvalidateRect(new_h, null(), 0);
                            }
                        }
                        app.hovered_id = new_hover;
                    }
                    // Decay waveform peak-hold caps smoothly.
                    let t_now = (now % 3_600_000) as f32 * 0.00034;
                    let wave_amp = if app.mouth > 0.02 {
                        app.mouth
                    } else if app.busy {
                        0.55
                    } else {
                        0.08
                    };
                    for i in 0..111usize {
                        let si = i as i32 - 55;
                        let env = 1.0 - si.abs() as f32 / 56.0;
                        let osc = (si as f32 * 0.42 + t_now * if app.mouth > 0.02 { 14.0 } else { 8.0 }).sin().abs();
                        let bar_h = 32.0 * wave_amp * osc * env + 2.0;
                        if bar_h >= app.wave_peaks[i] {
                            app.wave_peaks[i] = bar_h;
                        } else {
                            app.wave_peaks[i] = (app.wave_peaks[i] - dt * 26.0).max(bar_h);
                        }
                    }
                    // Adaptive timer pacing: ~33 FPS active/animating, ~10 FPS gentle breathing idle.
                    let want_fast = app.busy || app.mouth > 0.01 || app.slide != 0 || app.boot < 1.0 || app.ripple < 1.0;
                    SetTimer(hwnd, 1, if want_fast { 30 } else { 95 }, None);
                    let mut got_audio = false;
                    for raw_lvl in app.audio_rx.try_iter() {
                        let gated = audio::apply_echo_guard(raw_lvl, app.busy, app.echo_guard);
                        app.mouth += (gated - app.mouth) * 0.65;
                        got_audio = true;
                        dirty = true;
                    }
                    if !got_audio && app.mouth > 0.0 {
                        app.mouth = (app.mouth * 0.82).max(0.0);
                        if app.mouth < 0.01 {
                            app.mouth = 0.0;
                        }
                    }
                    if app.face && app.sheet.is_empty() && IsIconic(hwnd) == 0 {
                        let mut cursor = zeroed();
                        let mut client = zeroed();
                        GetClientRect(hwnd, &mut client);
                        let mut look = (0., 0.);
                        if GetCursorPos(&mut cursor) != 0
                            && ScreenToClient(hwnd, &mut cursor) != 0
                            && PtInRect(&client, cursor) != 0
                        {
                            look = (
                                cursor.x as f32 / client.right as f32 - 0.46,
                                cursor.y as f32 / client.bottom as f32 - 0.46,
                            );
                        }
                        if (look.0 - app.gaze.0).abs() > 0.002 || (look.1 - app.gaze.1).abs() > 0.002 {
                            dirty = true;
                        }
                        app.gaze.0 += (look.0 - app.gaze.0) * 0.25;
                        app.gaze.1 += (look.1 - app.gaze.1) * 0.25;
                    }
                    if now - last >= 1100 {
                        last = now;
                        app.metrics.update();
                        dirty = true;
                    }
                    for sample in gpu_rx.try_iter() {
                        app.metrics.gauges[2] = sample;
                        dirty = true;
                    }
                    if now - last_check >= 60000 {
                        last_check = now;
                        if has_rules() {
                            local("/tick".into(), out.clone());
                        }
                    }
                    deck.tick(&mut app);
                    for doc in documents.try_iter() {
                        show_document(input, &mut app.chat, &doc);
                        dirty = true;
                    }
                    for notice in notices.try_iter() {
                        app.chat.notice(notice);
                        dirty = true;
                    }
                    for event in rx.try_iter() {
                        dirty = true;
                        match event {
                            Event::Current(id) => {
                                current = id;
                                app.busy = true;
                            }
                            Event::Notice(s) => app.chat.notice(s),
                            Event::Restored(prompt, reply) => app.chat.restore(prompt, reply),
                            Event::Review(id, details) => {
                                app.ripple = 0.0;
                                audio::play_cue(audio::Cue::Alert, app.sfx);
                                if !app.chat.approval(&details) {
                                    continue;
                                }
                                let confirm=format!("Pending gateway request (may be from another task).\nApprove this exact operation?\n\n{details}");
                                let choice = MessageBoxW(
                                    hwnd,
                                    wide(&confirm).as_ptr(),
                                    wide("Arani approval").as_ptr(),
                                    MB_YESNOCANCEL | MB_ICONWARNING | MB_DEFBUTTON3,
                                );
                                if choice == IDYES || choice == IDNO {
                                    let _ = tx.send(Command::Resolve(id, choice == IDYES));
                                }
                            }
                            Event::Health(model) => {
                                app.online = true;
                                app.model = model;
                                if !app.busy {
                                    app.status = "ONLINE".into()
                                }
                            }
                            Event::Tasks(tasks) => {
                                app.tasks = tasks;
                                error.clear();
                            }
                            Event::Status(s) => {
                                if app.status != s {
                                    app.chat.notice(format!("Task status: {s}"));
                                }
                                app.status = s;
                                app.online = true;
                            }
                            Event::Done(status, s) => {
                                current = None;
                                app.busy = false;
                                app.ripple = 0.0;
                                audio::play_cue(audio::Cue::Done, app.sfx);
                                app.status = "ONLINE".into();
                                app.chat.reply(&status, s);
                                app.comm_flash = 1.0;
                            }
                            Event::Error(e, active) => {
                                if e != error {
                                    app.chat.notice(e.clone());
                                    error = e;
                                }
                                app.online = false;
                                app.busy = active;
                                if !active {
                                    current = None;
                                }
                                app.status = if active { "RECONNECTING" } else { "OFFLINE" }.into();
                            }
                        }
                    }
                    if dirty && IsIconic(hwnd) == 0 {
                        last_paint = now;
                        InvalidateRect(hwnd, null(), 0);
                    }
                }
                _ => {
                    TranslateMessage(&msg);
                    DispatchMessageW(&msg);
                }
            }
        }
        app.media = None;
        if _com.is_ok() {
            windows::Win32::System::Com::CoUninitialize();
        }
        let _ = UnregisterHotKey(hwnd, 1);
        DeleteObject(f);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn snapshot(chat: &Chat) -> Vec<(&'static str, String)> {
        chat.cards.iter().map(|card| {
            assert_eq!(card.text.last(), Some(&0));
            (card.tag, String::from_utf16(&card.text[..card.text.len()-1]).unwrap())
        }).collect()
    }

    #[test]
    fn chat_measures_only_new_cards_until_width_changes() {
        let mut chat = Chat::default();
        chat.notice("one");
        chat.notice("two");
        let calls = Cell::new(0);
        let measure = |_: &Card| {
            calls.set(calls.get() + 1);
            40
        };
        assert_eq!(chat.layout(300, 80, measure), 100);
        for _ in 0..100 {
            chat.layout(300, 80, measure);
        }
        assert_eq!(calls.get(), 2);
        chat.scroll_by(i32::MAX);
        chat.scroll_by(i32::MAX);
        assert_eq!(chat.scroll.get(), 20);
        chat.scroll_by(-1);
        assert_eq!(chat.scroll.get(), 19);
        chat.layout(300, 95, measure);
        assert_eq!(chat.scroll.get(), 5);
        assert_eq!(calls.get(), 2);
        chat.notice("three");
        assert_eq!(chat.layout(300, 80, measure), 150);
        assert_eq!(calls.get(), 3);
        chat.scroll_by(i32::MIN);
        assert_eq!(chat.scroll.get(), 0);
        chat.layout(301, 80, measure);
        assert_eq!(calls.get(), 6);
    }

    #[test]
    fn history_evicts_oldest_and_limits_utf16_storage() {
        let mut chat = Chat::default();
        for n in 0..MAX_CARDS + 2 {
            chat.notice(n.to_string());
        }
        assert_eq!(chat.cards.len(), MAX_CARDS);
        assert_eq!(snapshot(&chat)[0].1, "2");
        chat.notice("a".repeat(MAX_TEXT_UNITS / 2));
        chat.notice("b".repeat(MAX_TEXT_UNITS / 2));
        assert_eq!(chat.cards.len(), 1);
        assert_eq!(chat.units, MAX_TEXT_UNITS / 2 + 1);
        chat.notice("🪐".repeat(MAX_TEXT_UNITS / 2));
        assert!(chat.units <= MAX_TEXT_UNITS);
        assert!(snapshot(&chat)[0].1.ends_with("[Display truncated]"));
        chat.notice("next");
        assert_eq!(chat.units, 5);
        assert_eq!(chat.layout(300, 80, |_| 40), 50);
    }

    #[test]
    fn visible_cards_keep_roles_and_return_to_newest_message() {
        let mut chat = Chat::default();
        chat.push("YOU", "first\nsecond".into());
        chat.reply("completed", "* **Bitcoin Core:** Released `v32.2`.".into());
        chat.scroll.set(100);
        chat.notice("Offline\r\nCheck gateway");
        assert_eq!(chat.scroll.get(), 0);
        assert_eq!(snapshot(&chat), vec![
            ("YOU", "first\nsecond".into()),
            ("ARANI · COMPLETED", "• Bitcoin Core: Released v32.2.".into()),
            ("SYSTEM", "Offline\nCheck gateway".into()),
        ]);
    }

    #[test]
    fn restored_turns_and_live_results_share_one_ordered_transcript() {
        let mut chat = Chat::default();
        chat.restore("first\nquestion".into(), Some(("completed".into(), "answer".into())));
        chat.restore("last question".into(), None);
        chat.notice("Task status: RUNNING");
        chat.reply("failed", "error in __init__.py\n  at line 3".into());
        assert_eq!(snapshot(&chat), vec![
            ("YOU", "first\nquestion".into()),
            ("ARANI · COMPLETED", "answer".into()),
            ("YOU", "last question".into()),
            ("SYSTEM", "Task status: RUNNING".into()),
            ("ARANI · FAILED", "error in __init__.py\n  at line 3".into()),
        ]);
    }

    #[test]
    fn long_approval_ends_with_visible_browser_instructions() {
        let mut chat = Chat::default();
        assert!(chat.approval("short"));
        assert!(!chat.approval(&"x".repeat(1801)));
        assert_eq!(chat.cards.len(), 3);
        assert!(snapshot(&chat).last().unwrap().1.contains("browser"));
    }

    #[test]
    fn document_is_a_draft_and_never_overwrites_input() {
        unsafe {
            let edit = || {
                CreateWindowExW(
                    0,
                    wide("EDIT").as_ptr(),
                    null(),
                    ES_MULTILINE as u32,
                    0,
                    0,
                    360,
                    80,
                    null_mut(),
                    null_mut(),
                    null_mut(),
                    null(),
                )
            };
            let input = edit();
            let mut chat = Chat::default();
            assert!(!input.is_null());
            show_document(input, &mut chat, "/undo");
            let mut buf = [0; 256];
            let n = GetWindowTextW(input, buf.as_mut_ptr(), 256);
            assert_eq!(
                String::from_utf16_lossy(&buf[..n as usize]),
                "Document content for review:\r\n/undo"
            );
            assert!(chat.cards.is_empty());
            show_document(input, &mut chat, "second");
            assert_eq!(GetWindowTextLengthW(input), n);
            assert_eq!(snapshot(&chat), vec![("SYSTEM", "second".into())]);
            DestroyWindow(input);
        }
    }
}
