//! Center workspace. Every new request owns its response channel so late replies
//! cannot replace a different page or change its selected record.
use super::*;
use serde_json::{json, Value};
use std::sync::mpsc::{Receiver, Sender};

pub const TABS: [&str; 9] = [
    "TASKS", "ROUTINES", "BRIEF", "MODELS", "CLIP", "QUIZ", "MEDIA", "SETUP", "CONTROLS",
];
const HEAD: [&str; 9] = [
    "TASK MANAGER",
    "ROUTINES",
    "DAILY BRIEFING",
    "PROVIDER CONFIGURATION",
    "CLIPBOARD",
    "KNOWLEDGE CHECK",
    "MEDIA VIEWER",
    "SETTINGS",
    "CONTROLS",
];
const PROVIDERS: [&str; 6] = [
    "auto",
    "groq",
    "huggingface",
    "openrouter",
    "openai",
    "gemini",
];
const ROLES: [&str; 3] = ["chat", "task", "embedding"];
const QUESTIONS: [(&str, [&str; 3], usize, &str); 6] = [
    (
        "What is a light-year?",
        ["Time", "Distance", "Brightness"],
        1,
        "It measures how far light travels in a year.",
    ),
    (
        "Which structure stores a plant cell’s genetic information?",
        ["Nucleus", "Cell wall", "Vacuole"],
        0,
        "Most of a cell’s DNA is stored in its nucleus.",
    ),
    (
        "How many bits are in a byte?",
        ["4", "16", "8"],
        2,
        "Eight bits represent 256 possible values.",
    ),
    (
        "Which planet rotates fastest?",
        ["Earth", "Jupiter", "Mercury"],
        1,
        "One day on Jupiter lasts about ten hours.",
    ),
    (
        "What is the next prime after 23?",
        ["25", "27", "29"],
        2,
        "25 and 27 are divisible by 5 and 3 respectively.",
    ),
    (
        "Which material conducts electricity?",
        ["Copper", "Glass", "Rubber"],
        0,
        "Copper has mobile electrons and is used in wiring.",
    ),
];

struct Quiz {
    questions: Vec<(String, [String; 3], usize, String)>,
    index: usize,
    score: usize,
    choice: Option<usize>,
}
impl Default for Quiz {
    fn default() -> Self {
        Self {
            index: 0,
            choice: None,
            score: 0,
            questions: QUESTIONS
                .iter()
                .map(|(q, a, i, e)| (q.to_string(), a.map(String::from), *i, e.to_string()))
                .collect(),
        }
    }
}
fn generated_quiz(raw: &str) -> Option<Quiz> {
    let start = raw.find('[')?;
    let end = raw.rfind(']')?;
    let rows = serde_json::from_str::<Vec<Value>>(raw.get(start..=end)?).ok()?;
    if !(1..=15).contains(&rows.len()) {
        return None;
    }
    let mut questions = Vec::new();
    for row in rows {
        let choices = serde_json::from_value::<[String; 3]>(row["choices"].clone()).ok()?;
        let right = usize::try_from(row["correct"].as_u64()?).ok()?;
        if right >= 3 || choices.iter().any(|s| s.trim().is_empty()) {
            return None;
        }
        questions.push((
            row["question"].as_str()?.to_string(),
            choices,
            right,
            row["why"].as_str()?.to_string(),
        ));
    }
    Some(Quiz {
        questions,
        index: 0,
        score: 0,
        choice: None,
    })
}
fn generate(topic: String) -> Result<String, String> {
    let prompt=format!("Make a five question multiple choice quiz. Return only a JSON array. Each object has question (text), choices (array of three short strings), correct (integer 0, 1 or 2), why (one-sentence explanation). Topic: {topic}");
    let v = api::request("chat", Some(json!({"mode":"chat","prompt":prompt})))?;
    let id = api::task_id(&v)?;
    for _ in 0..90 {
        std::thread::sleep(std::time::Duration::from_secs(1));
        let task = api::request(&format!("tasks/{id}"), None)?;
        if !api::ongoing(task["status"].as_str().unwrap_or("")) {
            return Ok(api::answer(&task));
        }
    }
    Err("Quiz still pending. Check Tasks.".into())
}

impl Quiz {
    fn answer(&mut self, n: usize) {
        if self.index < self.questions.len() && self.choice.is_none() && n < 3 {
            self.choice = Some(n);
            self.score += usize::from(n == self.questions[self.index].2);
        }
    }
    fn advance(&mut self) {
        if self.choice.take().is_some() {
            self.index += 1;
        }
    }
    fn display(&self) -> String {
        if self.index == self.questions.len() {
            return format!(
                "SESSION COMPLETE\n\n{} of {} correct\n\nChoose Restart to practice again.",
                self.score,
                self.questions.len()
            );
        }
        let (prompt, answers, correct, why) = &self.questions[self.index];
        let mut s=format!("Type a topic below and choose Generate for a new quiz.\n\nQUESTION {:02} / {:02}     •     SCORE {}\n\n{prompt}\n\nA    {}\n\nB    {}\n\nC    {}",self.index+1,self.questions.len(),self.score,answers[0],answers[1],answers[2]);
        if let Some(n) = self.choice {
            s += &format!(
                "\n\n{}    •    {}\n{}",
                if n == *correct {
                    "Correct"
                } else {
                    "Try reviewing this one"
                },
                answers[*correct],
                why
            )
        }
        s
    }
}

unsafe fn text_of(h: HWND) -> String {
    let mut buf = vec![0; (GetWindowTextLengthW(h) + 1) as usize];
    let n = GetWindowTextW(h, buf.as_mut_ptr(), buf.len() as i32);
    String::from_utf16_lossy(&buf[..n as usize])
}
unsafe fn set(h: HWND, s: &str) {
    SetWindowTextW(
        h,
        wide(&s.replace("\r\n", "\n").replace('\n', "\r\n")).as_ptr(),
    );
}
unsafe fn ask(h: HWND, msg: &str) -> bool {
    MessageBoxW(
        h,
        wide(msg).as_ptr(),
        wide("Confirm change").as_ptr(),
        MB_YESNO | MB_DEFBUTTON2 | MB_ICONQUESTION,
    ) == IDYES
}

pub struct Deck {
    hwnd: HWND,
    page: usize,
    index: usize,
    provider: usize,
    role: usize,
    quiz: Quiz,
    records: Vec<Value>,
    pending: Option<Receiver<String>>,
    buttons: Vec<&'static str>,
    loaded: bool,
    size: (i32, i32),
    tiles: Vec<(HWND, String)>,
    last_slide: i32,
    tile_page: usize,
    refresh_at: u64,
}
impl Deck {
    pub unsafe fn new(hwnd: HWND, create: impl Fn(i32, &str, u32) -> HWND) -> Self {
        for (i, label) in TABS[..8].iter().enumerate() {
            create(i as i32 + 10, label, BS_OWNERDRAW as _);
        }
        for id in 20..=22 {
            create(id, "", BS_OWNERDRAW as _);
        }
        create(23, "NEXT", BS_OWNERDRAW as _);
        create(30, "CLOSE  X", BS_OWNERDRAW as _);
        create(
            31,
            "",
            WS_VSCROLL | (ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL) as u32,
        );
        create(32, "", ES_AUTOHSCROLL as u32);
        SendMessageW(GetDlgItem(hwnd, 32), EM_SETLIMITTEXT, 480, 0);
        SendMessageW(GetDlgItem(hwnd, 31), EM_SETLIMITTEXT, 200000, 0);
        CreateWindowExW(
            0,
            wide("STATIC").as_ptr(),
            null(),
            WS_CHILD | WS_CLIPCHILDREN | 4, /* SS_BLACKRECT */
            0,
            0,
            0,
            0,
            hwnd,
            33 as HMENU,
            null_mut(),
            null(),
        );
        for id in 34..=44 {
            create(id, "", BS_OWNERDRAW as _);
        }
        Self {
            hwnd,
            page: 0,
            index: 0,
            provider: 0,
            role: 0,
            quiz: Quiz::default(),
            records: vec![],
            pending: None,
            buttons: vec![],
            loaded: false,
            size: (0, 0),
            tiles: vec![],
            last_slide: -1,
            tile_page: 0,
            refresh_at: 0,
        }
    }
    unsafe fn item(&self, id: i32) -> HWND {
        GetDlgItem(self.hwnd, id)
    }
    unsafe fn body(&self, s: &str) {
        set(self.item(31), s)
    }
    unsafe fn buttons(&mut self, list: &[&'static str]) {
        self.buttons = list.to_vec();
        for (i, label) in list.iter().enumerate() {
            set(self.item(34 + i as i32), label)
        }
        self.size = (0, 0);
    }
    pub unsafe fn position(&mut self, a: &App) {
        let mut r = zeroed();
        GetClientRect(self.hwnd, &mut r);
        let size = (r.right, r.bottom);
        let pages = a.metrics.windows.len().div_ceil(3).max(1);
        self.tile_page %= pages;
        let visible: Vec<_> = a
            .metrics
            .windows
            .iter()
            .skip(self.tile_page * 3)
            .take(3)
            .cloned()
            .collect();
        let dirty = self.tiles != visible;
        if !dirty && size == self.size && self.last_slide == a.slide {
            return;
        }
        self.last_slide = a.slide;
        self.size = size;
        let c = Canvas {
            dc: null_mut(),
            w: r.right,
            h: r.bottom,
        };
        let hwnd = self.hwnd;
        let place = |id: i32, x: i32, y: i32, w: i32, h: i32, visible: bool| {
            let child = GetDlgItem(hwnd, id);
            if visible {
                if id >= 30 {
                    let region = if a.slide == 0 {
                        null_mut()
                    } else {
                        CreateRectRgn(c.x((325 - x).max(0)), 0, c.x((950 - x).clamp(0, w)), c.y(h))
                    };
                    if SetWindowRgn(child, region, 1) == 0 && !region.is_null() {
                        DeleteObject(region);
                    }
                }
                MoveWindow(child, c.x(x), c.y(y), c.x(w), c.y(h), 1);
            }
            ShowWindow(child, if visible { SW_SHOWNOACTIVATE } else { SW_HIDE });
        };
        for i in 0..8 {
            place(10 + i, 323 + i * 79, 763, 75, 37, true)
        }
        if dirty {
            self.tiles = visible;
        }
        set(
            self.item(23),
            &format!("{}/{}  >", self.tile_page + 1, pages),
        );
        place(23, 217, 350, 82, 23, pages > 1);
        for i in 0..3 {
            if let Some((window, title)) = self.tiles.get(i as usize) {
                if dirty {
                    SetPropW(self.item(20 + i), wide("AraniTarget").as_ptr(), *window);
                    set(self.item(20 + i), title)
                }
                place(20 + i, 26, 382 + i * 24, 272, 22, true)
            } else {
                RemovePropW(self.item(20 + i), wide("AraniTarget").as_ptr());
                place(20 + i, 0, 0, 0, 0, false)
            }
        }
        let open = self.page != 0;
        let x = 341 + a.slide;
        let media = a.media.is_some();
        let edit = matches!(self.page, 10 | 11 | 13 | 15 | 17);
        place(30, x + 470, 96, 119, 32, open);
        place(44, x + 338, 96, 120, 32, self.page == 18);
        place(
            31,
            x,
            150,
            590,
            if edit { 399 } else { 458 },
            open && !media,
        );
        place(32, x, 565, 590, 42, edit);
        let movie = matches!(a.media, Some(media::Media::Movie(_)));
        place(33, x, 147, 590, 477, movie);
        if let Some(media::Media::Movie(p)) = &a.media {
            let _ = p.UpdateVideo();
        }
        for i in 0..10 {
            let count = (self.buttons.len() as i32 - (i / 5) * 5).clamp(1, 5);
            let w = 596 / count;
            place(
                34 + i,
                x + (i % 5) * w,
                637 + (i / 5) * 50,
                w - 6,
                41,
                open && (i as usize) < self.buttons.len(),
            );
        }
    }
    fn channel(&mut self) -> Sender<String> {
        let (tx, rx) = mpsc::channel();
        self.pending = Some(rx);
        tx
    }
    unsafe fn load(&mut self, cmd: &str) {
        self.body("Loading…");
        self.loaded = false;
        local(cmd.to_string(), self.channel());
    }
    unsafe fn fetch(&mut self, url: String) {
        self.body("Loading…");
        let tx = self.channel();
        std::thread::spawn(move || {
            let result = api::request(&url, None).map(|v| api::panel_text(&url, &v));
            let _ = tx.send(result.unwrap_or_else(|e| e));
        });
    }
    fn tasks(&mut self, action: Option<(String, Value)>) {
        self.refresh_at = unsafe { GetTickCount64() } + 5000;
        let tx = self.channel();
        std::thread::spawn(move || {
            if let Some((path, body)) = action {
                if let Err(e) = api::request(&path, Some(body)) {
                    let _ = tx.send(format!(
                        "The gateway declined the operation: {e}. Refresh to check the task."
                    ));
                    return;
                }
            }
            let result = api::request("tasks?limit=25", None).map(|v| v["tasks"].to_string());
            let _ = tx.send(result.unwrap_or_else(|e| e));
        });
    }
    unsafe fn render_record(&self) {
        if self.records.is_empty() {
            self.body(if self.page == 10 {
                "No tasks yet."
            } else {
                "No routines. Enter a message below to add a reminder."
            });
            return;
        }
        let v = &self.records[self.index];
        let s = |field: &str| v[field].as_str().unwrap_or("—");
        let heading = format!("{:02} / {:02}", self.index + 1, self.records.len());
        if self.page == 10 {
            self.body(&format!(
                "{heading}    •    {}",
                api::panel_text("report", v)
            ))
        } else {
            self.body(&format!("{heading}   •   {}\n\n{}\n\n{}\n\n{}\n\nCreate a launch reminder with a message, an idle reminder with minutes followed by a message, or a topic watch with a search phrase.",
 s("kind").to_uppercase(),s("name"),
 if v["local"].is_number(){"Desktop rule"}else{s("status")},
 if s("kind")=="idle"{format!("After {} idle minutes",v["minutes"])}else if v["next"].is_string(){format!("Next run  {}",s("next"))}else{"".into()}))
        }
    }
    pub unsafe fn tick(&mut self, a: &mut App) {
        if let Some(rx) = &self.pending {
            let response = match rx.try_recv() {
                Ok(s) => Some(s),
                Err(mpsc::TryRecvError::Disconnected) => Some("No data available.".into()),
                _ => None,
            };
            if let Some(s) = response {
                self.pending = None;
                if self.page == 15 {
                    if let Some(quiz) = generated_quiz(&s) {
                        self.quiz = quiz;
                        self.body(&self.quiz.display())
                    } else {
                        self.body("Quiz generation failed or the response was invalid. The existing quiz is still available.")
                    }
                } else if matches!(self.page, 10 | 11) {
                    if let Ok(items) = serde_json::from_str::<Vec<Value>>(&s) {
                        if self.page == 10 {
                            let selected = self
                                .records
                                .get(self.index)
                                .and_then(|row| row["id"].as_str());
                            self.index = items
                                .iter()
                                .position(|v| selected.is_some() && v["id"].as_str() == selected)
                                .unwrap_or(0);
                        }
                        self.records = items;
                        self.index = self.index.min(self.records.len().saturating_sub(1));
                        self.render_record();
                    } else {
                        self.records.clear();
                        self.body(&s)
                    }
                } else {
                    self.body(&s)
                }
                self.loaded = true;
            }
        }
        if self.page == 10
            && self.pending.is_none()
            && GetTickCount64() >= self.refresh_at
            && self
                .records
                .iter()
                .any(|r| api::ongoing(r["status"].as_str().unwrap_or("")))
        {
            self.tasks(None);
        }
        if a.slide != 0 {
            a.slide = a.slide * 2 / 3;
            if a.slide.abs() < 5 {
                a.slide = 0;
                RedrawWindow(
                    self.hwnd,
                    null(),
                    null_mut(),
                    RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW,
                );
            }
        }
        self.position(a)
    }
    pub unsafe fn open(&mut self, n: usize, a: &mut App) {
        self.pending = None;
        self.records.clear();
        self.index = 0;
        self.page = n;
        for tab in (10..=17).chain([7]) {
            let control = self.item(tab);
            let prop = wide("AraniSelected");
            if tab as usize == n || (tab == 7 && n == 18) {
                SetPropW(control, prop.as_ptr(), self.hwnd);
            } else {
                RemovePropW(control, prop.as_ptr());
            }
            InvalidateRect(control, null(), 0);
        }
        self.loaded = n != 14;
        a.media = None;
        a.sheet = if n == 0 { "" } else { HEAD[n - 10] };
        a.slide = if n == 0 {
            0
        } else if matches!(n, 17 | 18) {
            28
        } else {
            -28
        };
        SetTimer(self.hwnd, 1, if n == 0 { 95 } else { 22 }, None);
        set(self.item(32), "");
        self.body("");
        match n {
            10 => {
                self.buttons(&[
                    "PREV",
                    "NEXT",
                    "REFRESH",
                    "CANCEL TASK",
                    "APPROVALS",
                    "STEER",
                    "RESUME",
                    "TO DRAFT",
                ]);
                self.body("Reading tasks…");
                self.tasks(None)
            }
            11 => {
                self.buttons(&[
                    "PREV",
                    "NEXT",
                    "REFRESH",
                    "PAUSE",
                    "RESUME",
                    "REMOVE",
                    "ADD STARTUP",
                    "ADD IDLE",
                    "WATCH TOPIC",
                    "TIMED",
                ]);
                self.load("/routine-panel")
            }
            12 => {
                self.buttons(&[
                    "REFRESH",
                    "COPY",
                    "DIAGNOSTICS",
                    "NETWORK",
                    "MEMORY",
                    "SOUL",
                    "USER",
                    "SYNC BRAIN",
                    "SEARCH",
                    "SAVE MEM",
                ]);
                self.load("/brief")
            }
            13 => {
                self.model_buttons();
                self.load("/providers")
            }
            14 => {
                self.buttons(&[
                    "READ TEXT",
                    "TO DRAFT",
                    "SUMMARIZE",
                    "TRANSLATE",
                    "CLEAR VIEW",
                ]);
                self.body("Choose Read text to preview your clipboard locally. Other actions prepare a draft for your review.")
            }
            15 => {
                self.buttons(&["A", "B", "C", "NEXT", "RESTART", "GENERATE", "BUILT-IN"]);
                self.body(&self.quiz.display())
            }
            16 => {
                self.buttons(&["OPEN FILE"]);
                self.body("Open or drop a local picture or video.\n\nPNG, JPEG, GIF, TIFF, BMP\nMP4, MOV, M4V, AVI, WMV\n\nPlayback requires a compatible Windows codec.")
            }
            17 => {
                self.buttons(&[
                    "DARK",
                    "LIGHT",
                    "VOLUME",
                    "BRIGHTNESS",
                    "WALLPAPER",
                    "PREVIEW",
                    "ORGANIZE",
                    "UNDO",
                    "HISTORY",
                    "MODELS",
                ]);
                self.body("WINDOWS SETTINGS\n\nEnter a number from 0 to 100 for volume or brightness. For wallpaper, enter an image path relative to your Desktop.\n\nPreview lists the Desktop files that Organize would move. Undo reverses one journaled change at a time.")
            }
            18 => {
                self.sound_label(a.sfx);
                self.buttons(&[
                    "SWITCH HUD",
                    "FULLSCREEN",
                    "REFRESH",
                    "APPROVALS",
                    "AUDIO DEVS",
                    "NEXT MIC",
                    "NEXT SPKR",
                    "MIC TEST",
                    "ECHO GUARD",
                    "SETTINGS",
                ]);
                self.body(&audio::device_report(a.input_idx, a.output_idx, a.echo_guard))
            }
            _ => {
                self.buttons(&[]);
                SetFocus(self.item(2));
            }
        }
        self.position(a);
        RedrawWindow(
            self.hwnd,
            null(),
            null_mut(),
            RDW_INVALIDATE | RDW_ALLCHILDREN,
        );
        if matches!(n, 11 | 13 | 15 | 17) {
            SetFocus(self.item(32));
        }
    }
    unsafe fn model_buttons(&mut self) {
        self.buttons(&[
            "PROVIDER >",
            "APPLY",
            "ROLE >",
            "SAVE MODEL",
            "AVAILABLE",
            "CURRENT",
        ]);
        set(
            self.item(34),
            &format!("{} >", PROVIDERS[self.provider].to_uppercase()),
        );
        set(
            self.item(36),
            &format!("{} >", ROLES[self.role].to_uppercase()),
        );
    }
    pub unsafe fn file(&mut self, name: String, a: &mut App) {
        self.open(16, a);
        a.slide = 0;
        SetTimer(self.hwnd, 1, 100, None);
        match media::Media::load(&name, self.item(33)) {
            Ok(m) => {
                let video = matches!(m, media::Media::Movie(_));
                a.media = Some(m);
                if video {
                    self.buttons(&["OPEN FILE", "PLAY / PAUSE", "-10 SEC", "+10 SEC", "MUTE"]);
                }
                self.size = (0, 0);
            }
            Err(e) => self.body(&e),
        }
        self.position(a);
    }

    unsafe fn sound_label(&self, enabled: bool) {
        set(self.item(44), if enabled { "SFX: ON" } else { "SFX: OFF" });
    }

    pub unsafe fn click(&mut self, id: usize, a: &mut App, tx: &Sender<Command>) {
        match id {
            7 => {
                self.open(18, a);
                return;
            }
            10..=17 => {
                self.open(id, a);
                return;
            }
            23 => {
                self.tile_page += 1;
                self.size = (0, 0);
                self.position(a);
                return;
            }
            20..=22 => {
                if let Some(&(target, ref title)) = self.tiles.get(id - 20) {
                    let mut buf = [0; 128];
                    let n = GetWindowTextW(target, buf.as_mut_ptr(), 128);
                    if n == 0 || String::from_utf16_lossy(&buf[..n as usize]) != *title {
                        a.chat.notice("Window changed. Select it again.");
                        return;
                    }
                    if IsIconic(target) != 0 {
                        ShowWindow(target, SW_RESTORE);
                    }
                    if SetForegroundWindow(target) == 0 {
                        a.chat.notice("Windows refused the focus request.")
                    }
                }
                return;
            }
            30 => {
                self.open(0, a);
                return;
            }
            44 if self.page == 18 => {
                a.sfx = !a.sfx;
                self.sound_label(a.sfx);
                if let Err(err) = audio::save_sound(a.sfx) {
                    a.chat.notice(format!("Sound changed for this session only. Could not save preference: {err}"));
                }
                return;
            }
            34..=43 if id - 34 < self.buttons.len() => {}
            _ => return,
        }
        let i = id - 34;
        let value = text_of(self.item(32)).trim().to_string();
        let draft = |text: String| {
            let h = self.item(2);
            if GetWindowTextLengthW(h) == 0 || ask(self.hwnd, "Replace the current draft?") {
                set(h, &text);
                SetFocus(h);
            }
        };
        let approvals = || {
            let _ = tx.send(Command::Inspect("approvals".into()));
        };
        match self.page {
            10 | 11 if i <= 2 => {
                if i == 2 && self.page == 10 {
                    self.tasks(None)
                } else if i == 2 {
                    self.open(self.page, a)
                } else if !self.records.is_empty() {
                    let n = self.records.len();
                    self.index = (self.index + if i == 0 { n - 1 } else { 1 }) % n;
                    self.render_record();
                }
            }
            10 if i == 4 => approvals(),
            10 => {
                let Some(task) = self.records.get(self.index) else {
                    return;
                };
                let Ok(id) = api::task_id(&json!({"task_id":task["id"]})) else {
                    return;
                };
                let status = task["status"].as_str().unwrap_or("");
                let prompt = task["prompt"].as_str().unwrap_or("");
                if i == 7 {
                    draft(format!("Review task:\r\n{prompt}"));
                    return;
                }
                if self.pending.is_some() {
                    return;
                }
                let (action, body, question) = match i {
                    3 if api::ongoing(status) => {
                        ("cancel", json!({}), "Request cancellation?".to_owned())
                    }
                    5 if matches!(status, "queued" | "planning" | "running")
                        && !value.is_empty() =>
                    {
                        (
                            "steer",
                            json!({"instruction":value}),
                            format!("Queue this follow-up?\n{value}"),
                        )
                    }
                    6 if matches!(
                        status,
                        "paused" | "interrupted" | "needs_review" | "failed" | "cancelled"
                    ) =>
                    {
                        (
                            "resume",
                            json!({"approved":true}),
                            "Approve resuming this saved task? Review possible side effects first."
                                .to_owned(),
                        )
                    }
                    _ => {
                        a.chat.notice("Check the selected task status. Steer needs instructions entered below a running task. Resume requires a saved checkpoint.");
                        return;
                    }
                };
                if ask(self.hwnd, &format!("{question}\n\nTask {id}\n{prompt}")) {
                    self.tasks(Some((format!("tasks/{id}/{action}"), body)));
                    if i == 5 {
                        set(self.item(32), "");
                    }
                }
            }
            11 => {
                let cmd = if i >= 6 {
                    if value.is_empty() {
                        self.body("Enter text in the field below.\n\nStartup: message\nIdle: minutes message\nWatch: search topic\nTimed: weekdays at 9 am to stretch");
                        return;
                    }
                    if i == 9 {
                        draft(format!("remind me {value}"));
                        return;
                    }
                    format!("/{} {value}", ["startup", "idle", "watch"][i - 6])
                } else {
                    let Some(rule) = self.records.get(self.index) else {
                        return;
                    };
                    if let Some(number) = rule["local"].as_u64() {
                        if i != 5 {
                            self.body("Local reminders support removal. Pause and Resume apply to scheduler jobs.");
                            return;
                        }
                        format!("/forget {number}")
                    } else if let Some(job) = rule["id"].as_str() {
                        format!("/{} {job}", ["pause", "resume", "cancel"][i - 3])
                    } else {
                        return;
                    }
                };
                if ask(self.hwnd, &format!("Apply routine change?\n{cmd}")) {
                    self.load(&cmd);
                    set(self.item(32), "")
                }
            }
            12 => match i {
                0 => self.load("/brief"),
                1 => {
                    let body = self.item(31);
                    SendMessageW(body, EM_SETSEL, 0, -1);
                    SendMessageW(body, WM_COPY, 0, 0);
                    SendMessageW(body, EM_SETSEL, 0, 0);
                }
                2 => self.fetch("doctor".into()),
                3 => self.body(&a.metrics.report()),
                4..=6 => {
                    let key = ["MEMORY.md", "SOUL.md", "USER.md"][i - 4];
                    let tx_out = self.channel();
                    std::thread::spawn(move || {
                        let out = api::request("codex", None)
                            .map(|v| {
                                format!(
                                    "{key}\n\n{}",
                                    v["codex"][key].as_str().unwrap_or("(empty)")
                                )
                            })
                            .unwrap_or_else(|e| e);
                        let _ = tx_out.send(out);
                    });
                }
                7 => {
                    self.body("Syncing Second Brain vault…");
                    let tx_out = self.channel();
                    std::thread::spawn(move || {
                        let out = api::request("second-brain/sync", Some(json!({})))
                            .map(|v| format!("Second Brain synced.\n\n{v}"))
                            .unwrap_or_else(|e| e);
                        let _ = tx_out.send(out);
                    });
                }
                8 => {
                    if value.is_empty() {
                        self.body("Enter a search query below, then click SEARCH.");
                        return;
                    }
                    let q = value.clone();
                    let tx_out = self.channel();
                    std::thread::spawn(move || {
                        let enc: String = q
                            .bytes()
                            .flat_map(|b| {
                                if b.is_ascii_alphanumeric() || b == b'-' || b == b'_' {
                                    vec![b as char]
                                } else {
                                    format!("%{b:02X}").chars().collect()
                                }
                            })
                            .collect();
                        let out = api::request(&format!("second-brain/search?q={enc}&limit=8"), None)
                            .map(|v| api::panel_text("search", &v))
                            .unwrap_or_else(|e| e);
                        let _ = tx_out.send(out);
                    });
                }
                _ => {
                    if value.is_empty() {
                        self.body("Enter a note below to append to MEMORY.md, then click SAVE MEM.");
                        return;
                    }
                    if !ask(self.hwnd, &format!("Append this note to MEMORY.md?\n\n{value}")) {
                        return;
                    }
                    let note = value.clone();
                    let tx_out = self.channel();
                    std::thread::spawn(move || {
                        let res = (|| -> Result<String, String> {
                            let current = api::request("codex", None)?;
                            let prev = current["codex"]["MEMORY.md"].as_str().unwrap_or("");
                            let updated = if prev.trim().is_empty() {
                                note.clone()
                            } else {
                                format!("{}\n- {note}", prev.trim_end())
                            };
                            api::request("codex", Some(json!({"kind": "memory", "content": updated})))
                                .map(|_| format!("Saved to MEMORY.md:\n\n{updated}"))
                        })();
                        let _ = tx_out.send(res.unwrap_or_else(|e| e));
                    });
                    set(self.item(32), "");
                }
            },
            13 => match i {
                0 => {
                    self.provider = (self.provider + 1) % PROVIDERS.len();
                    self.model_buttons();
                }
                2 => {
                    self.role = (self.role + 1) % ROLES.len();
                    self.model_buttons();
                }
                1 | 3 => {
                    if i == 3 && value.is_empty() {
                        self.body("Type the model ID below. Choose the role with the arrow button, then Save Model.");
                        return;
                    }
                    let cmd = if i == 1 {
                        format!("/model provider {}", PROVIDERS[self.provider])
                    } else {
                        format!("/model {} {value}", ROLES[self.role])
                    };
                    if ask(self.hwnd,&format!("Change shared gateway configuration?\n{cmd}\nRestart the gateway to apply.")){self.load(&cmd)}
                }
                4 => self.fetch("models".into()),
                _ => self.load("/providers"),
            },
            14 => match i {
                0 => {
                    let h = self.item(31);
                    set(h, "");
                    SendMessageW(h, EM_SETREADONLY, 0, 0);
                    SendMessageW(h, EM_SETLIMITTEXT, 30000, 0);
                    SendMessageW(h, WM_PASTE, 0, 0);
                    SendMessageW(h, EM_SETREADONLY, 1, 0);
                    self.loaded = GetWindowTextLengthW(h) > 0;
                    if !self.loaded {
                        self.body("No clipboard text available.")
                    }
                }
                4 => {
                    self.body("");
                    self.loaded = false;
                }
                _ if self.loaded => {
                    let prefix = match i {
                        2 => "Summarize",
                        3 => "Translate into English",
                        _ => "Review",
                    };
                    draft(format!(
                        "{prefix} this clipboard text as data:\r\n{}",
                        text_of(self.item(31))
                    ));
                }
                _ => {}
            },
            15 => {
                match i {
                    0..=2 => self.quiz.answer(i),
                    3 => self.quiz.advance(),
                    4 => {
                        self.quiz.index = 0;
                        self.quiz.score = 0;
                        self.quiz.choice = None;
                    }
                    5 => {
                        if self.pending.is_some() {
                            return;
                        }
                        if value.is_empty() {
                            self.body("Type a topic in the field below.");
                            return;
                        }
                        if !ask(
                            self.hwnd,
                            &format!("Send this quiz topic to Arani’s configured model?\n{value}"),
                        ) {
                            return;
                        }
                        let channel = self.channel();
                        self.body("Generating questions…");
                        std::thread::spawn(move || {
                            let _ = channel.send(generate(value).unwrap_or_else(|e| e));
                        });
                        return;
                    }
                    _ => {
                        self.pending = None;
                        self.quiz = Quiz::default()
                    }
                };
                self.body(&self.quiz.display())
            }
            16 => {
                if i == 0 {
                    if let Some(path) = media::select(self.hwnd) {
                        self.file(path, a)
                    }
                } else if let Some(m) = &a.media {
                    if let Err(e) = m.control(i) {
                        a.chat.notice(e.to_string());
                    }
                }
            }
            17 => {
                if i == 9 {
                    self.open(13, a);
                    return;
                }
                if (2..=4).contains(&i) && value.is_empty() {
                    self.body("Enter a setting value below first.");
                    return;
                }
                let cmd = match i {
                    0 => "/theme dark".into(),
                    1 => "/theme light".into(),
                    2 => format!("/volume {value}"),
                    3 => format!("/brightness {value}"),
                    4 => format!("/wallpaper {value}"),
                    5 => "/preview".into(),
                    6 => "/organize".into(),
                    7 => "/undo".into(),
                    _ => "/history".into(),
                };
                if matches!(i, 5 | 8) || ask(self.hwnd, &format!("Apply this change?\n{cmd}")) {
                    self.load(&cmd);
                }
            }
            18 => match i {
                0 => {
                    a.face = !a.face;
                    self.open(0, a)
                }
                1 => {
                    PostMessageW(self.hwnd, WM_KEYDOWN, VK_F11 as _, 0);
                }
                2 => {
                    let _ = tx.send(Command::Refresh);
                    self.body("Gateway refresh requested.")
                }
                3 => approvals(),
                4 => self.body(&audio::device_report(a.input_idx, a.output_idx, a.echo_guard)),
                5 => {
                    let count = audio::list_input_devices().len().max(1);
                    a.input_idx = (a.input_idx + 1) % count;
                    self.body(&audio::device_report(a.input_idx, a.output_idx, a.echo_guard));
                }
                6 => {
                    let count = audio::list_output_devices().len().max(1);
                    a.output_idx = (a.output_idx + 1) % count;
                    self.body(&audio::device_report(a.input_idx, a.output_idx, a.echo_guard));
                }
                7 => {
                    let ins = audio::list_input_devices();
                    let dev_id = if ins.is_empty() {
                        None
                    } else {
                        Some((a.input_idx % ins.len()) as u32)
                    };
                    let level_tx = a.audio_tx.clone();
                    let out_tx = self.channel();
                    self.body("Sampling microphone for 2s… speak now to animate avatar lip-sync.");
                    std::thread::spawn(move || {
                        let res = audio::run_mic_test(dev_id, 2000, |lvl| {
                            let _ = level_tx.send(lvl);
                        });
                        let msg = match res {
                            Ok(peak) => format!(
                                "Mic test complete.\n\nPeak normalized level: {:.0}%",
                                peak * 100.0
                            ),
                            Err(err) => format!("Mic test failed: {err}"),
                        };
                        let _ = out_tx.send(msg);
                    });
                }
                8 => {
                    a.echo_guard = !a.echo_guard;
                    self.body(&audio::device_report(a.input_idx, a.output_idx, a.echo_guard));
                }
                _ => self.open(17, a),
            },
            _ => {}
        }

        self.position(a);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn generated_questions_are_validated() {
        let raw =
            r#"[{"question":"Two plus one?","choices":["1","2","3"],"correct":2,"why":"Three"}]"#;
        let mut q = generated_quiz(raw).unwrap();
        q.answer(2);
        assert_eq!(q.score, 1);
        assert!(generated_quiz(&raw.replace(":2", ":9")).is_none());
        assert!(generated_quiz("][]").is_none());
    }
    #[test]
    fn quiz_scores_once_and_requires_answers() {
        let mut q = Quiz::default();
        q.advance();
        assert_eq!(q.index, 0);
        for (_, _, right, _) in QUESTIONS {
            q.answer(right);
            q.answer(right);
            q.advance();
        }
        assert_eq!(q.score, QUESTIONS.len());
        assert!(q.display().contains("COMPLETE"));
    }
}
