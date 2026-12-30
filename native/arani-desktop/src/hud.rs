use super::*;
use std::f32::consts::TAU;
pub const BG: u32 = 0x00060a;
pub const PANEL: u32 = 0x010d14;
const EDGE: u32 = 0x0d3347;
const EDGE_HI: u32 = 0x1a5c7a;
const DIM: u32 = 0x3a8a9a;
const CYAN: u32 = 0x00d4ff;
const ICE: u32 = 0x8ffcff;
const GREEN: u32 = 0x00ff88;
const AMBER: u32 = 0xffb547;
pub fn rgb(c: u32) -> u32 {
    (c >> 16) | ((c & 255) << 16) | (c & 0xff00)
}
pub struct Canvas {
    pub dc: HDC,
    pub w: i32,
    pub h: i32,
}
impl Canvas {
    pub fn x(&self, x: i32) -> i32 {
        x * self.w / 1400
    }
    pub fn y(&self, y: i32) -> i32 {
        y * self.h / 850
    }
    fn rect(&self, x: i32, y: i32, w: i32, h: i32) -> RECT {
        RECT {
            left: self.x(x),
            top: self.y(y),
            right: self.x(x + w),
            bottom: self.y(y + h),
        }
    }
    unsafe fn fill(&self, x: i32, y: i32, w: i32, h: i32, c: u32) {
        SetDCBrushColor(self.dc, rgb(c));
        FillRect(self.dc, &self.rect(x, y, w, h), GetStockObject(DC_BRUSH));
    }
    unsafe fn line(&self, x: i32, y: i32, a: i32, b: i32, c: u32) {
        SetDCPenColor(self.dc, rgb(c));
        MoveToEx(self.dc, self.x(x), self.y(y), null_mut());
        LineTo(self.dc, self.x(a), self.y(b));
    }
    unsafe fn label(&self, x: i32, y: i32, w: i32, s: &str, sz: i32, c: u32, align: u32) {
        let key = (self.y(sz).max(11), sz < 16);
        thread_local! {
            static FONTS: std::cell::RefCell<std::collections::HashMap<(i32, bool), HFONT>> =
                std::cell::RefCell::new(std::collections::HashMap::new());
        }
        let f = FONTS.with(|cache| {
            let mut map = cache.borrow_mut();
            *map.entry(key).or_insert_with(|| font(key.0, key.1))
        });
        let old = SelectObject(self.dc, f);
        SetTextColor(self.dc, rgb(c));
        let mut buf = wide(s);
        DrawTextW(
            self.dc,
            buf.as_mut_ptr(),
            -1,
            &mut self.rect(x, y, w, sz + 9),
            align | DT_SINGLELINE | DT_NOPREFIX | DT_VCENTER | DT_END_ELLIPSIS,
        );
        SelectObject(self.dc, old);
    }
    unsafe fn panel(&self, x: i32, y: i32, w: i32, h: i32, title: &str, tag: &str) {
        let cut = 10;
        let pts = [
            POINT { x: self.x(x + cut), y: self.y(y) },
            POINT { x: self.x(x + w), y: self.y(y) },
            POINT { x: self.x(x + w), y: self.y(y + h - cut) },
            POINT { x: self.x(x + w - cut), y: self.y(y + h) },
            POINT { x: self.x(x), y: self.y(y + h) },
            POINT { x: self.x(x), y: self.y(y + cut) },
        ];
        let old_brush = SelectObject(self.dc, GetStockObject(DC_BRUSH));
        let old_pen = SelectObject(self.dc, GetStockObject(DC_PEN));
        SetDCBrushColor(self.dc, rgb(PANEL));
        SetDCPenColor(self.dc, rgb(EDGE_HI));
        Polygon(self.dc, pts.as_ptr(), pts.len() as i32);
        SetDCBrushColor(self.dc, rgb(0x021722));
        FillRect(self.dc, &self.rect(x + 1, y + 1, w - 2, 30), GetStockObject(DC_BRUSH));
        SelectObject(self.dc, old_brush);
        SelectObject(self.dc, old_pen);
        self.line(x, y + 31, x + w, y + 31, EDGE);
        self.line(x + cut, y, x + w, y, EDGE_HI);
        self.line(x, y + cut, x + cut, y, CYAN);
        self.line(x + cut, y, x + cut + 22, y, CYAN);
        self.line(x + w, y + h - cut, x + w - cut, y + h, CYAN);
        self.line(x + w - cut - 22, y + h, x + w - cut, y + h, CYAN);
        self.line(x + w - 18, y, x + w, y, CYAN);
        self.fill(x + 11, y + 10, 3, 12, CYAN);
        self.label(x + 22, y + 5, w - 110, title, 14, ICE, 0);
        self.label(x + 90, y + 5, w - 102, tag, 12, CYAN, DT_RIGHT);
    }
    unsafe fn arc(&self, x: i32, y: i32, r: f32, start: f32, end: f32, c: u32) {
        let radius = r * (self.w as f32 / 1400.).min(self.h as f32 / 850.);
        let n = (((end - start).abs() * radius / 3.).ceil() as usize).max(1);
        SetDCPenColor(self.dc, rgb(c));
        for i in 0..=n {
            let a = start + (end - start) * i as f32 / n as f32;
            let px = self.x(x) + (a.cos() * radius).round() as i32;
            let py = self.y(y) + (a.sin() * radius).round() as i32;
            if i == 0 {
                MoveToEx(self.dc, px, py, null_mut());
            } else {
                LineTo(self.dc, px, py);
            }
        }
    }
    unsafe fn reactor(&self, a: &App) {
        let t = (GetTickCount64() % 3_600_000) as f32 * 0.00034;
        let (x, y) = (642, 397);
        for i in 0..180 {
            let angle = TAU * i as f32 / 180.;
            let r = if i % 15 == 0 {
                283.
            } else if i % 5 == 0 {
                276.
            } else {
                272.
            };
            self.arc(
                x,
                y,
                r,
                angle,
                angle + 0.014,
                if i % 15 == 0 { ICE } else { EDGE },
            );
        }
        for (radius, count, speed, frac, color, width) in [
            (265., 4, 0.1, 0.95, EDGE, 1),
            (256., 12, -0.2, 0.75, 0x077797, 2),
            (247., 3, 0.4, 0.62, CYAN, 2),
            (242., 3, 0.4, 0.62, EDGE, 1),
            (230., 36, -0.35, 0.84, 0x06425c, 6),
            (218., 6, -0.5, 0.7, EDGE, 1),
            (211., 4, 0.2, 0.42, 0x00aace, 1),
            (196., 3, -0.2, 0.96, EDGE, 1),
        ] {
            for i in 0..count {
                let start = TAU * i as f32 / count as f32 + speed * t;
                for j in 0..width {
                    self.arc(
                        x,
                        y,
                        radius + j as f32,
                        start,
                        start + TAU * frac / count as f32,
                        color,
                    )
                }
            }
        }
        if a.face {
            // A parametric point cloud with a tapered jaw, recessed eyes and raised nose.
            let scale = (self.w as f32 / 1400.).min(self.h as f32 / 850.);
            let yaw = t.sin() * 0.145 + a.gaze.0 * 0.50;
            let pitch = (t * 1.8).sin() * 0.045 + a.gaze.1 * 0.21;
            let scan = (t * 4.).sin();
            let blink = (t * 2.1).sin() > 0.995;
            static MESH: std::sync::OnceLock<Vec<(f32, f32, f32, u32)>> =
                std::sync::OnceLock::new();
            let points = MESH.get_or_init(|| {
                let mut points = Vec::new();
                for row in -76..77 {
                    let v = row as f32 / 77.;
                    for col in -60i32..61 {
                        let u = col as f32 / 60.;
                        let side = (1. - v * v).sqrt() * (1. - 0.33 * v.max(0.));
                        let xx = u * side;
                        let bump = |cx: f32, cy: f32, w: f32, h: f32| {
                            (-((xx.abs() - cx) / w).powi(2) - ((v - cy) / h).powi(2)).exp()
                        };
                        let eye = bump(0.36, -0.09, 0.21, 0.07);
                        let lip = bump(0., 0.44, 0.29, 0.025);
                        let depth = (1. - u * u).sqrt() * side
                            + 0.32 * bump(0., 0.1, 0.13, 0.28)
                            + 0.12 * bump(0., 0.22, 0.16, 0.08)
                            - 0.17 * eye
                            + 0.08 * bump(0.38, -0.21, 0.31, 0.065)
                            + 0.09 * bump(0., 0.4, 0.27, 0.12)
                            - 0.08 * lip;

                        let brow = bump(0.36, -0.19, 0.25, 0.035);
                        let nose = bump(0.0, 0.09, 0.075, 0.22);
                        let mouth = bump(0., 0.44, 0.28, 0.044);
                        let light = (0.30 + 0.48 * depth + 0.2 * xx - 0.35 * eye
                            + 0.30 * brow
                            + 0.34 * nose
                            - 0.7 * mouth)
                            .clamp(0., 1.);
                        let color = if eye > 0.56 {
                            0xd9ffff
                        } else if lip > 0.36 {
                            0x011424
                        } else if row % 6 == 0 || col % 9 == 0 {
                            0x00e4ff
                        } else {
                            ((210. * light) as u32) << 8 | (240. * light) as u32
                        };
                        points.push((xx, v, depth, color));
                    }
                }
                points
            });
            let (sin, cos) = yaw.sin_cos();
            let bw = ((340. * scale).ceil() as i32).max(2);
            let bh = ((420. * scale).ceil() as i32).max(2);
            let half_w = bw / 2;
            let half_h = bh / 2;
            let mut pixels = vec![BG; (bw * bh) as usize];
            for &(xx, v, depth, color) in points {
                let jaw = if v > 0.43 {
                    a.mouth * 0.11 * ((v - 0.43) / 0.57).min(1.0)
                } else {
                    0.0
                };
                let px = half_w + ((xx * cos + depth * sin) * 128. * scale) as i32;
                let py = half_h + (((v + jaw) * 181. + depth * (7. + pitch * 128.)) * scale) as i32;
                if px < 0 || py < 0 || px >= bw || py >= bh {
                    continue;
                }
                let eye = color == 0xd9ffff;
                let lip_open = color == 0x011424 && a.mouth > 0.08;
                let tint = if eye && blink {
                    0x07465b
                } else if lip_open {
                    CYAN
                } else if (v - scan).abs() < 0.013 {
                    ICE
                } else {
                    color
                };
                let idx = (py * bw + px) as usize;
                pixels[idx] = tint;
                if ((eye && !blink) || color == 0x00e4ff || lip_open) && px + 1 < bw {
                    pixels[idx + 1] = tint;
                }
            }
            let bmi = BITMAPINFO {
                bmiHeader: BITMAPINFOHEADER {
                    biSize: size_of::<BITMAPINFOHEADER>() as u32,
                    biWidth: bw,
                    biHeight: -bh,
                    biPlanes: 1,
                    biBitCount: 32,
                    biCompression: BI_RGB as u32,
                    ..zeroed()
                },
                bmiColors: [zeroed()],
            };
            SetDIBitsToDevice(
                self.dc,
                self.x(x) - half_w,
                self.y(y) - half_h,
                bw as u32,
                bh as u32,
                0,
                0,
                0,
                bh as u32,
                pixels.as_ptr().cast(),
                &bmi,
                DIB_RGB_COLORS,
            );
        } else {
            for i in 0..42 {
                let angle = i as f32 * TAU / 42. + t;
                for j in 0..25 {
                    self.arc(
                        x,
                        y,
                        139. + j as f32,
                        angle,
                        angle + 0.105,
                        if i % 7 == 0 { ICE } else { 0x008eaf },
                    )
                }
            }
            let scale = (self.w as f32 / 1400.).min(self.h as f32 / 850.);
            let energy = a.mouth.max(if a.busy { 0.35 } else { 0.0 });
            let pulse = (t * if a.busy { 12. } else { 4. }).sin() * (1. + energy * 1.4);
            let pen = SelectObject(self.dc, GetStockObject(NULL_PEN));
            let brush = SelectObject(self.dc, GetStockObject(DC_BRUSH));
            let (cx, cy) = (self.x(x), self.y(y));
            for i in (1..=136).rev() {
                let light = (1.0 - i as f32 / 136.).powf(1.7);
                let rim = (-(i as f32 - 88.).powi(2) / 32.).exp();
                let col = (((light * 425.).min(255.) as u32) << 16)
                    | (((20. + light * 555. + rim * 100.).min(255.) as u32) << 8)
                    | ((34. + light * 820. + rim * 145.).min(255.) as u32);
                let r = (i as f32 * scale * (1. + pulse * 0.024)).round() as i32;
                SetDCBrushColor(self.dc, rgb(col));
                Ellipse(self.dc, cx - r, cy - r, cx + r + 1, cy + r + 1);
            }
            SelectObject(self.dc, brush);
            SelectObject(self.dc, pen);
            // True 3D perspective-projected orbital gimbal rings (depth-cued back vs front).
            let fov = 420.0f32;
            let yaw_g = t * 1.3 + a.gaze.0 * 0.8;
            let pitch_g = t * 0.7 + a.gaze.1 * 0.5;
            for &(ring_r, tilt_x, tilt_z, speed) in &[
                (172.0f32, 0.55f32, 0.25f32, 1.0f32),
                (152.0f32, -0.78f32, 0.62f32, -1.35f32),
                (128.0f32, 1.08f32, -0.45f32, 1.8f32),
            ] {
                let rr = ring_r * (1.0 + energy * 0.14);
                let (s_x, c_x) = (tilt_x + pitch_g).sin_cos();
                let (s_z, c_z) = (tilt_z + yaw_g * speed).sin_cos();
                let segs = 72usize;
                for i in 0..segs {
                    let a0 = TAU * i as f32 / segs as f32;
                    let a1 = TAU * (i + 1) as f32 / segs as f32;
                    let project = |ang: f32| -> (i32, i32, f32) {
                        let lx = rr * ang.cos();
                        let ly = rr * ang.sin();
                        // Rotate around X then Z for true 3D tumbling ring.
                        let y1 = ly * c_x;
                        let z1 = ly * s_x;
                        let rx = lx * c_z - y1 * s_z;
                        let ry = lx * s_z + y1 * c_z;
                        let rz = z1;
                        let persp = fov / (fov + rz);
                        (
                            cx + (rx * persp * scale).round() as i32,
                            cy + (ry * persp * scale).round() as i32,
                            rz,
                        )
                    };
                    let (x0, y0, z0) = project(a0);
                    let (x1, y1, _) = project(a1);
                    let c = if z0 < 0.0 {
                        if energy > 0.2 && i % 6 == 0 {
                            ICE
                        } else {
                            CYAN
                        }
                    } else {
                        EDGE
                    };
                    SetDCPenColor(self.dc, rgb(c));
                    MoveToEx(self.dc, x0, y0, null_mut());
                    LineTo(self.dc, x1, y1);
                }
            }
            // Perspective-projected 3D Fibonacci core point sphere reacting to audio energy.
            let core_r = 78.0 * (1.0 + energy * 0.22 + pulse * 0.04);
            let golden = std::f32::consts::PI * (3.0 - 5.0f32.sqrt());
            let (sy, cy_rot) = (t * 1.9).sin_cos();
            let (sx, cx_rot) = (t * 0.9).sin_cos();
            for i in 0..96 {
                let ny = 1.0 - (i as f32 / 95.0) * 2.0;
                let rad = (1.0 - ny * ny).sqrt();
                let theta = golden * i as f32;
                let px0 = theta.cos() * rad * core_r;
                let py0 = ny * core_r;
                let pz0 = theta.sin() * rad * core_r;
                let rx = px0 * cy_rot + pz0 * sy;
                let rz1 = -px0 * sy + pz0 * cy_rot;
                let ry = py0 * cx_rot - rz1 * sx;
                let rz = py0 * sx + rz1 * cx_rot;
                let persp = fov / (fov + rz);
                let sxp = cx + (rx * persp * scale).round() as i32;
                let syp = cy + (ry * persp * scale).round() as i32;
                let col = if rz < 0.0 {
                    if energy > 0.15 { ICE } else { CYAN }
                } else {
                    0x055068
                };
                SetPixelV(self.dc, sxp, syp, rgb(col));
                if rz < -15.0 {
                    SetPixelV(self.dc, sxp + 1, syp, rgb(col));
                }
            }
        }
        self.label(
            356,
            700,
            572,
            if a.busy {
                "P R O C E S S I N G"
            } else if a.online {
                "S T A N D B Y"
            } else {
                "D I S C O N N E C T E D"
            },
            15,
            CYAN,
            DT_CENTER,
        );
        let wave_amp = if a.mouth > 0.02 {
            a.mouth
        } else if a.busy {
            0.55
        } else {
            0.06
        };
        for i in -55i32..=55 {
            let env = 1. - i.abs() as f32 / 56.;
            let osc = (i as f32 * 0.42 + t * if a.mouth > 0.02 { 14. } else { 8. }).sin().abs();
            let h = (32. * wave_amp * osc * env) as i32 + 2;
            let bar_col = if a.mouth > 0.35 && h > 16 {
                ICE
            } else if a.mouth > 0.02 || a.busy {
                CYAN
            } else {
                EDGE
            };
            self.line(x + i * 5, 740 - h, x + i * 5, 740 + h, bar_col)
        }
    }
    pub unsafe fn draw(&self, a: &App) {
        let stock = SelectObject(self.dc, GetStockObject(DC_PEN));
        SetBkMode(self.dc, TRANSPARENT as i32);
        self.fill(0, 0, 1400, 850, BG);
        for x in (330..950).step_by(31) {
            self.line(x, 83, x, 794, 0x02131c)
        }
        for y in (83..795).step_by(31) {
            self.line(326, y, 949, y, 0x02131c)
        }
        self.arc(44, 38, 23., 0., TAU, CYAN);
        self.arc(44, 38, 17., 0., TAU, EDGE);
        self.label(24, 22, 40, "A", 22, ICE, DT_CENTER);
        self.label(82, 8, 240, "A R A N I", 24, 0xe5ffff, 0);
        self.label(82, 40, 275, "01   /   PERSONAL AI SYSTEM", 12, DIM, 0);
        self.line(16, 73, 1384, 73, EDGE);
        self.fill(535, 18, 216, 39, 0x03212c);
        self.label(
            539,
            25,
            208,
            &a.status,
            15,
            if a.online { GREEN } else { AMBER },
            DT_CENTER,
        );
        let mut now = zeroed();
        GetLocalTime(&mut now);
        self.label(
            1150,
            7,
            221,
            &format!("{:02}:{:02}:{:02}", now.wHour, now.wMinute, now.wSecond),
            25,
            ICE,
            DT_RIGHT,
        );
        self.label(
            1150,
            40,
            221,
            &format!("{:02}  /  {:02}  /  {}", now.wDay, now.wMonth, now.wYear),
            12,
            DIM,
            DT_RIGHT,
        );
        self.panel(16, 88, 292, 246, "SYSTEMS", "LIVE");
        for (i, name) in ["CPU", "MEMORY", "GPU", "DISK"].iter().enumerate() {
            let x = 91 + (i % 2) as i32 * 142;
            let y = 171 + (i / 2) as i32 * 103;
            let v = a.metrics.gauges[i];
            let level = v.unwrap_or(0);
            for j in 0..4 {
                let r = 40. + j as f32;
                self.arc(x, y, r, 2.3, 7.13, EDGE);
                self.arc(
                    x,
                    y,
                    r,
                    2.3,
                    2.3 + 4.83 * level as f32 / 100.,
                    if level >= 90 { AMBER } else { CYAN },
                )
            }
            self.label(
                x - 48,
                y - 19,
                96,
                &v.map_or("--".into(), |n| format!("{n}%")),
                20,
                ICE,
                DT_CENTER,
            );
            self.label(x - 48, y + 10, 96, name, 12, DIM, DT_CENTER);
        }
        self.panel(16, 346, 292, 110, "WINDOWS", "");
        if a.metrics.windows.is_empty() {
            self.label(28, 390, 257, "No visible windows", 13, DIM, 0);
        }
        let rates = &a.metrics.rates[a.metrics.rates.len().saturating_sub(60)..];
        self.panel(
            16,
            468,
            292,
            93,
            "NETWORK",
            &format!("{} KiB/s", rates.last().unwrap_or(&0)),
        );
        let max = (*rates.iter().max().unwrap_or(&1)).max(1);
        for (i, p) in rates.windows(2).enumerate() {
            let x = 296 - ((rates.len() - i - 1) * 267 / 59) as i32;
            self.line(
                x,
                548 - (p[0] * 39 / max) as i32,
                x + 5,
                548 - (p[1] * 39 / max) as i32,
                CYAN,
            )
        }
        self.panel(16, 573, 292, 105, "STATUS", "");
        let mins = GetTickCount64() / 60000;
        for (i, (label, value)) in [
            ("UPTIME", format!("{:02}h {:02}m", mins / 60, mins % 60)),
            ("PLATFORM", "WINDOWS  /  X64".into()),
            ("ENGINE", a.model.clone()),
        ]
        .iter()
        .enumerate()
        {
            let y = 608 + i as i32 * 21;
            self.label(29, y, 75, label, 12, DIM, 0);
            self.label(110, y, 185, value, 12, ICE, DT_RIGHT);
        }
        self.panel(16, 690, 292, 110, "TASKS", "RECENT");
        if a.tasks.is_empty() {
            self.label(29, 730, 263, "No recent tasks", 13, DIM, 0);
        }
        for (i, s) in a.tasks.iter().enumerate() {
            self.label(29, 725 + i as i32 * 23, 265, s, 12, ICE, 0)
        }
        if a.sheet.is_empty() {
            self.reactor(a);
        } else {
            if a.slide > 0 {
                self.reactor(a);
            }
            let save = SaveDC(self.dc);
            IntersectClipRect(self.dc, self.x(324), self.y(86), self.x(951), self.y(746));
            let x = 325 + a.slide;
            self.panel(x, 88, 625, 656, a.sheet, "");
            self.line(x + 16, 621, x + 605, 621, EDGE);
            if let Some(viewer) = &a.media {
                viewer.paint(self);
                self.label(x + 16, 694, 590, &viewer.status(), 14, ICE, DT_CENTER);
            }
            RestoreDC(self.dc, save);
        }
        self.panel(969, 88, 415, 488, "COMMUNICATIONS", "LOG");
        self.panel(969, 588, 415, 212, "COMMAND", "INPUT");
        self.label(
            985,
            629,
            384,
            "DROP TEXT, PDF, DOCX OR PPTX TO REVIEW",
            13,
            DIM,
            DT_CENTER,
        );
        self.line(16, 814, 1384, 814, EDGE);
        self.label(
            18,
            820,
            450,
            "ARANI   /   NATIVE WINDOWS CLIENT",
            12,
            DIM,
            0,
        );
        self.label(
            510,
            820,
            370,
            "ENTER   SEND     /     F11   FULLSCREEN",
            12,
            DIM,
            DT_CENTER,
        );
        self.label(
            970,
            820,
            410,
            "LOCAL GATEWAY   •   127.0.0.1:8765",
            12,
            DIM,
            DT_RIGHT,
        );
        SelectObject(self.dc, stock);
    }
}
