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
}
unsafe fn log(h: HWND, msg: &str) {
    let text = wide(&format!(
        "{}\r\n\r\n",
        msg.replace('\0', "")
            .replace("\r\n", "\n")
            .replace('\n', "\r\n")
    ));
    SendMessageW(h, EM_SETSEL, usize::MAX, -1);
    SendMessageW(h, EM_REPLACESEL, 0, text.as_ptr() as _);
    SendMessageW(h, EM_SCROLLCARET, 0, 0);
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
        (1, 983, 130, 386, 430),
        (2, 985, 659, 382, 77),
        (3, 985, 749, 183, 36),
        (4, 1183, 749, 184, 36),
        (5, 976, 20, 106, 34),
        (6, 1093, 20, 98, 34),
        (7, 846, 20, 118, 34),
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
        WM_COMMAND if (w >> 16) == BN_CLICKED as usize && (3..=43).contains(&w) => {
            PostMessageW(hwnd, WM_APP, w, 0);
            0
        }
        WM_ERASEBKGND => 1,
        WM_DRAWITEM => {
            let d = &*(l as *const DRAWITEMSTRUCT);
            let dc = d.hDC;
            let selected = !GetPropW(d.hwndItem, wide("AraniSelected").as_ptr()).is_null();
            let tile = GetPropW(d.hwndItem, wide("AraniTarget").as_ptr());
            let is_accent = d.CtlID == 4;
            let is_primary = d.CtlID == 3;
            let accent = if is_accent { 0xffb547 } else { 0x00d4ff };
            let bg = if selected || d.itemState & ODS_SELECTED != 0 {
                0x003349
            } else if is_primary {
                0x001f2e
            } else {
                0x011621
            };
            SetDCBrushColor(dc, rgb(bg));
            FillRect(dc, &d.rcItem, GetStockObject(DC_BRUSH));
            let old_pen = SelectObject(dc, GetStockObject(DC_PEN));
            SetDCPenColor(dc, rgb(if selected || is_primary { accent } else { 0x0d3347 }));
            let old_br = SelectObject(dc, GetStockObject(NULL_BRUSH));
            Rectangle(dc, d.rcItem.left, d.rcItem.top, d.rcItem.right, d.rcItem.bottom);
            SelectObject(dc, old_br);
            SelectObject(dc, old_pen);
            SetDCBrushColor(dc, rgb(accent));
            FillRect(
                dc,
                &RECT {
                    left: d.rcItem.left,
                    top: d.rcItem.top,
                    right: d.rcItem.left + if is_primary || is_accent || selected { 3 } else { 2 },
                    bottom: d.rcItem.bottom,
                },
                GetStockObject(DC_BRUSH),
            );
            SetBkMode(dc, TRANSPARENT as i32);
            SetTextColor(dc, rgb(if is_accent { 0xffb547 } else if selected || is_primary { 0xe5ffff } else { 0x8ffcff }));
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
            let f = font(
                if bounds.right - bounds.left < 90 {
                    12
                } else {
                    14
                },
                true,
            );
            let old = SelectObject(dc, f);
            DrawTextW(
                dc,
                buf.as_mut_ptr(),
                -1,
                &mut bounds,
                DT_SINGLELINE | DT_VCENTER | align | DT_END_ELLIPSIS | DT_NOPREFIX,
            );
            SelectObject(dc, old);
            DeleteObject(f);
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
    history: HWND,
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
        log(history, "Clear your draft before loading a file.");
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
    log(history, "Use a UTF-8 text, code or data file up to 24 KB.");
}
unsafe fn show_document(input: HWND, history: HWND, doc: &str) {
    if GetWindowTextLengthW(input) > 0
        || doc.starts_with("Local command failed")
        || doc.starts_with("Local controls unavailable")
    {
        log(history, doc);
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
            WS_EX_ACCEPTFILES,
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
        let history = child(
            1,
            "",
            WS_VSCROLL | (ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL) as u32,
        );
        let input = child(
            2,
            "",
            (ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN) as u32,
        );
        SendMessageW(history, EM_SETLIMITTEXT, 2000000, 0);
        SendMessageW(input, EM_SETLIMITTEXT, 48000, 0);
        for (i, name) in ["SEND  >", "INTERRUPT", "HUD MODE", "REFRESH", "CONTROLS"]
            .iter()
            .enumerate()
        {
            child(i as i32 + 3, name, BS_OWNERDRAW as u32);
        }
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
        log(
            history,
            "ARANI   /   SYSTEM\r\nReady for text commands. Shift + Enter inserts a new line.",
        );
        ShowWindow(hwnd, SW_SHOW);
        SetFocus(input);
        SetTimer(hwnd, 1, 100, None);
        let mut msg = zeroed();
        let mut last = GetTickCount64();
        let mut last_paint = last;
        let mut error = String::new();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            let key = msg.wParam as u16;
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
                    && matches!(GetDlgCtrlID(target),3..=7|10..=17|20..=23|30|34..=43)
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
                    history,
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
                                            log(history, "No running agent task.");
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
                                    log(
                                        history,
                                        "Use /steer followed by instructions during an agent task.",
                                    );
                                    continue;
                                }
                                if !app.online {
                                    log(
                                        history,
                                        "Gateway offline. Start the backend and select Refresh.",
                                    );
                                    continue;
                                }
                                log(history, &format!("YOU\r\n{text}"));
                                SetWindowTextW(input, wide("").as_ptr());
                                SetFocus(input);
                                app.busy = true;
                                app.status = "SUBMITTING".into();
                                let _ = tx.send(Command::Send(text));
                            }
                        }
                        4 if app.busy => {
                            let _ = tx.send(Command::Cancel);
                            app.status = "STOPPING".into();
                        }
                        7 | 10..=43 => deck.click(msg.wParam, &mut app, &tx),
                        5 => app.face = !app.face,
                        6 => {
                            let _ = tx.send(Command::Refresh);
                        }
                        _ => {}
                    }
                    InvalidateRect(hwnd, null(), 0);
                }
                WM_TIMER => {
                    let now = GetTickCount64();
                    let mut dirty = app.busy || app.slide != 0 || app.mouth > 0.01 || now - last_paint >= 950;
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
                        show_document(input, history, &doc);
                        dirty = true;
                    }
                    for notice in notices.try_iter() {
                        log(history, &notice);
                        dirty = true;
                    }
                    for event in rx.try_iter() {
                        dirty = true;
                        match event {
                            Event::Current(id) => {
                                current = id;
                                app.busy = true;
                            }
                            Event::Notice(s) => log(history, &s),
                            Event::Review(id, details) => {
                                log(history, &format!("GATEWAY APPROVAL\n{details}"));
                                if details.len() > 1800 {
                                    log(history, "Review this long request in the browser.");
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
                                app.status = s;
                                app.online = true;
                            }
                            Event::Done(s) => {
                                current = None;
                                app.busy = false;
                                app.status = "ONLINE".into();
                                log(history, &format!("ARANI\r\n{s}"));
                            }
                            Event::Error(e, active) => {
                                if e != error {
                                    log(history, &format!("SYSTEM\r\n{e}"));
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
        DeleteObject(f);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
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
            let history = edit();
            assert!(!input.is_null() && !history.is_null());
            show_document(input, history, "/undo");
            let mut buf = [0; 256];
            let n = GetWindowTextW(input, buf.as_mut_ptr(), 256);
            assert_eq!(
                String::from_utf16_lossy(&buf[..n as usize]),
                "Document content for review:\r\n/undo"
            );
            assert_eq!(GetWindowTextLengthW(history), 0);
            show_document(input, history, "second");
            assert_eq!(GetWindowTextLengthW(input), n);
            assert!(GetWindowTextLengthW(history) > 0);
            DestroyWindow(input);
            DestroyWindow(history);
        }
    }
}
