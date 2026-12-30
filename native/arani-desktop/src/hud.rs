use super::*;
use std::f32::consts::TAU;
use windows_sys::Win32::Graphics::GdiPlus::*;

fn argb(alpha: u8, c: u32) -> u32 {
    ((alpha as u32) << 24) | (c & 0x00ff_ffff)
}

unsafe fn ensure_gdip() -> bool {
    static TOKEN: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *TOKEN.get_or_init(|| {
        let mut token = 0usize;
        let mut init: GdiplusStartupInput = zeroed();
        init.GdiplusVersion = 1;
        GdiplusStartup(&mut token, &init, null_mut()) == 0
    })
}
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
pub fn dim_rgb(c: u32, factor: f32) -> u32 {
    let f = factor.clamp(0.0, 1.0);
    let r = (((c >> 16) & 0xff) as f32 * f).round() as u32;
    let g = (((c >> 8) & 0xff) as f32 * f).round() as u32;
    let b = ((c & 0xff) as f32 * f).round() as u32;
    (r << 16) | (g << 8) | b
}
pub fn lerp_rgb(a: u32, b: u32, t: f32) -> u32 {
    let k = t.clamp(0.0, 1.0);
    let ch = |shift: u32| -> u32 {
        let ca = ((a >> shift) & 0xff) as f32;
        let cb = ((b >> shift) & 0xff) as f32;
        (ca + (cb - ca) * k).round().clamp(0.0, 255.0) as u32
    };
    (ch(16) << 16) | (ch(8) << 8) | ch(0)
}
pub fn ease_out_cubic(t: f32) -> f32 {
    let inv = 1.0 - t.clamp(0.0, 1.0);
    1.0 - inv * inv * inv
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
    unsafe fn panel(&self, x: i32, y: i32, w: i32, h: i32, title: &str, tag: &str, accent: u32) {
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
        self.line(x, y + cut, x + cut, y, accent);
        self.line(x + cut, y, x + cut + 24, y, accent);
        self.line(x + w, y + h - cut, x + w - cut, y + h, accent);
        self.line(x + w - cut - 24, y + h, x + w - cut, y + h, accent);
        self.line(x + w - 18, y, x + w, y, accent);
        self.fill(x + 11, y + 10, 3, 12, accent);
        self.label(x + 22, y + 5, w - 110, title, 14, ICE, 0);
        self.label(x + 90, y + 5, w - 102, tag, 12, accent, DT_RIGHT);
    }
    unsafe fn aa_arc(&self, x: i32, y: i32, r: f32, start_rad: f32, end_rad: f32, width: f32, alpha: u8, c: u32) {
        if !ensure_gdip() {
            self.arc(x, y, r, start_rad, end_rad, c);
            return;
        }
        let radius = r * (self.w as f32 / 1400.).min(self.h as f32 / 850.);
        let mut g: *mut GpGraphics = null_mut();
        if GdipCreateFromHDC(self.dc, &mut g) != 0 || g.is_null() {
            return;
        }
        let _ = GdipSetSmoothingMode(g, SmoothingModeAntiAlias);
        let mut pen: *mut GpPen = null_mut();
        if GdipCreatePen1(argb(alpha, c), width.max(1.0), UnitPixel, &mut pen) == 0 && !pen.is_null() {
            let cx = self.x(x) as f32;
            let cy = self.y(y) as f32;
            let start_deg = start_rad.to_degrees();
            let sweep_deg = (end_rad - start_rad).to_degrees();
            let _ = GdipDrawArc(g, pen, cx - radius, cy - radius, radius * 2.0, radius * 2.0, start_deg, sweep_deg);
            let _ = GdipDeletePen(pen);
        }
        let _ = GdipDeleteGraphics(g);
    }
    unsafe fn draw_chat_cards(&self, a: &App) {
        // Clip strictly inside COMMUNICATIONS card body (below header bar).
        let x0 = self.x(978);
        let y0 = self.y(124);
        let x1 = self.x(1375);
        let y1 = self.y(568);
        let save = SaveDC(self.dc);
        IntersectClipRect(self.dc, x0, y0, x1, y1);

        let box_w = (x1 - x0 - 8).max(120);
        let pad_x = 12;
        let pad_y = 8;
        let f_body = font(13, false);
        let f_head = font(11, true);
        let old_f = SelectObject(self.dc, f_body);
        SetBkMode(self.dc, TRANSPARENT as i32);

        let view_h = y1 - y0;
        let total_h = a.chat.layout(box_w, view_h, |card| {
            let inset = if card.tag == "YOU" { 20 } else { 4 };
            let mut mr = RECT { left: 0, top: 0, right: box_w - inset - pad_x * 2, bottom: 0 };
            DrawTextW(self.dc, card.text.as_ptr(), -1, &mut mr, DT_WORDBREAK | DT_CALCRECT | DT_NOPREFIX);
            (mr.bottom + pad_y * 2 + 18).max(40)
        });
        let mut cy = if total_h <= view_h { y0 + 2 + total_h } else { y1 + a.chat.scroll.get() };
        for card in a.chat.cards.iter().rev() {
            let ch = card.height.get();
            cy -= ch + CARD_GAP;
            if cy + ch < y0 {
                break;
            }
            if cy <= y1 {
                let tag = card.tag;
                let is_user = tag == "YOU";
                let is_sys = tag == "SYSTEM";
                let border_c = if is_user {
                    0x1a5c7a
                } else if is_sys {
                    0x2b4b59
                } else if tag.contains("FAILED") || tag.contains("CANCELLED") {
                    AMBER
                } else {
                    a.accent
                };
                let fill_c = if is_user {
                    0x062030
                } else if is_sys {
                    0x02121b
                } else {
                    0x021a27
                };
                let rx = if is_user { x0 + 22 } else { x0 + 2 };
                let rw = if is_user { box_w - 20 } else { box_w - 4 };
                let card_rect = RECT { left: rx, top: cy, right: rx + rw, bottom: cy + ch };

                // Soft rounded card via RoundRect + left glowing accent bar.
                let old_br = SelectObject(self.dc, GetStockObject(DC_BRUSH));
                let old_pn = SelectObject(self.dc, GetStockObject(DC_PEN));
                SetDCBrushColor(self.dc, rgb(fill_c));
                SetDCPenColor(self.dc, rgb(border_c));
                RoundRect(self.dc, card_rect.left, card_rect.top, card_rect.right, card_rect.bottom, 10, 10);
                SelectObject(self.dc, old_br);
                SelectObject(self.dc, old_pn);

                SetDCBrushColor(self.dc, rgb(border_c));
                FillRect(
                    self.dc,
                    &RECT { left: rx, top: cy + 6, right: rx + 3, bottom: cy + ch - 6 },
                    GetStockObject(DC_BRUSH),
                );

                // Header tag
                SelectObject(self.dc, f_head);
                SetTextColor(self.dc, rgb(if is_user { ICE } else { border_c }));
                let mut hr = RECT { left: rx + pad_x, top: cy + 5, right: rx + rw - pad_x, bottom: cy + 20 };
                let htag = wide(tag);
                DrawTextW(self.dc, htag.as_ptr(), -1, &mut hr, DT_SINGLELINE | DT_NOPREFIX);

                // Body text
                SelectObject(self.dc, f_body);
                SetTextColor(self.dc, rgb(if is_sys { 0x7cbac8 } else { 0xdbfaff }));
                let mut br = RECT { left: rx + pad_x, top: cy + 22, right: rx + rw - pad_x, bottom: cy + ch - 6 };
                DrawTextW(self.dc, card.text.as_ptr(), -1, &mut br, DT_WORDBREAK | DT_NOPREFIX);
            }
        }

        SelectObject(self.dc, old_f);
        DeleteObject(f_body);
        DeleteObject(f_head);
        RestoreDC(self.dc, save);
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
        let accent = a.accent;
        let glow_dim = dim_rgb(accent, 0.32);
        let boot_k = ease_out_cubic(a.boot);
        // Cinematic boot lock-on sweep ring (expands & completes in first 1.4s).
        if a.boot < 1.0 {
            self.arc(x, y, 292.0 * (0.65 + 0.35 * boot_k), -1.57, -1.57 + TAU * boot_k, ICE);
            self.arc(x, y, 286.0 * (0.65 + 0.35 * boot_k), 1.57, 1.57 + TAU * boot_k, accent);
        }
        // Shockwave ripple expanding outward on boot finish, task start/done, or approval.
        if a.ripple < 1.0 {
            let rk = ease_out_cubic(a.ripple);
            let rip_r = 72.0 + rk * 225.0;
            let fade = 1.0 - a.ripple;
            self.arc(x, y, rip_r, 0.0, TAU, lerp_rgb(EDGE, ICE, fade));
            if fade > 0.3 {
                self.arc(x, y, rip_r - 6.0, 0.0, TAU, dim_rgb(accent, fade));
            }
        }
        // 18 orbiting 3D data-packet particles with 3-dot fading comet tails accelerating while busy.
        let p_speed = if a.busy { 3.6 } else { 1.1 };
        let scale_p = (self.w as f32 / 1400.).min(self.h as f32 / 850.);
        let (cx_p, cy_p) = (self.x(x), self.y(y));
        for i in 0..18 {
            let dir = if i % 2 == 0 { 1.0 } else { -0.82 };
            let orbit_r = 190.0 + (i % 3) as f32 * 30.0;
            let tilt = 0.48 + (i % 4) as f32 * 0.25;
            for tail in (0..=2).rev() {
                let lag = tail as f32 * 0.08 * dir;
                let phase = i as f32 * 0.349 + t * p_speed * dir - lag;
                let px0 = phase.cos() * orbit_r;
                let py0 = phase.sin() * orbit_r * tilt.cos();
                let pz0 = phase.sin() * orbit_r * tilt.sin();
                let persp = 420.0 / (420.0 + pz0);
                let sxp = cx_p + (px0 * persp * scale_p).round() as i32;
                let syp = cy_p + (py0 * persp * scale_p).round() as i32;
                let base_col = if pz0 < -40.0 {
                    ICE
                } else if pz0 < 30.0 {
                    accent
                } else {
                    dim_rgb(accent, 0.4)
                };
                let pcol = dim_rgb(base_col, [1.0, 0.55, 0.25][tail]);
                SetPixelV(self.dc, sxp, syp, rgb(pcol));
                if tail == 0 && pz0 < 0.0 {
                    SetPixelV(self.dc, sxp + 1, syp, rgb(pcol));
                    SetPixelV(self.dc, sxp, syp + 1, rgb(pcol));
                }
            }
        }
        // Subtle ambient rotating compass ticks.
        for i in 0..180 {
            let angle = TAU * i as f32 / 180. + t * 0.08;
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
            (256., 12, -0.2, 0.75, glow_dim, 2),
            (247., 3, 0.4, 0.62, accent, 2),
            (242., 3, 0.4, 0.62, EDGE, 1),
            (230., 36, -0.35, 0.84, 0x06425c, 6),
            (218., 6, -0.5, 0.7, EDGE, 1),
            (211., 4, 0.2, 0.42, glow_dim, 1),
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
                            accent
                        }
                    } else {
                        EDGE
                    };
                    // 2-pass bloom: subtle wider halo behind bright front-hemisphere segments.
                    if z0 < 0.0 {
                        let halo_pen = CreatePen(PS_SOLID as i32, 3, rgb(glow_dim));
                        let prev = SelectObject(self.dc, halo_pen);
                        MoveToEx(self.dc, x0, y0, null_mut());
                        LineTo(self.dc, x1, y1);
                        SelectObject(self.dc, prev);
                        DeleteObject(halo_pen);
                    }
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
            if a.boot < 0.98 {
                "I N I T I A L I Z I N G"
            } else if a.mouth > 0.04 {
                "L I S T E N I N G"
            } else if a.busy {
                "P R O C E S S I N G"
            } else if a.online {
                "S T A N D B Y"
            } else {
                "D I S C O N N E C T E D"
            },
            15,
            accent,
            DT_CENTER,
        );
        let wave_amp = if a.mouth > 0.02 {
            a.mouth
        } else if a.busy {
            0.55
        } else {
            0.08
        };
        for i in -55i32..=55 {
            let idx = (i + 55) as usize;
            let env = 1. - i.abs() as f32 / 56.;
            let osc = (i as f32 * 0.42 + t * if a.mouth > 0.02 { 14. } else { 8. }).sin().abs();
            let h = (32. * wave_amp * osc * env) as i32 + 2;
            let peak_h = a.wave_peaks[idx].round() as i32;
            let bar_col = if a.mouth > 0.35 && h > 16 {
                ICE
            } else if a.mouth > 0.02 || a.busy {
                accent
            } else {
                dim_rgb(accent, 0.45)
            };
            self.line(x + i * 5, 740 - h, x + i * 5, 740 + h, bar_col);
            if peak_h > h + 2 {
                self.fill(x + i * 5 - 1, 740 - peak_h, 2, 2, ICE);
                self.fill(x + i * 5 - 1, 740 + peak_h, 2, 2, dim_rgb(accent, 0.7));
            }
        }
    }
    pub unsafe fn draw(&self, a: &App) {
        let stock = SelectObject(self.dc, GetStockObject(DC_PEN));
        SetBkMode(self.dc, TRANSPARENT as i32);
        self.fill(0, 0, 1400, 850, BG);
        let accent = a.accent;
        // Subtle cursor-driven parallax drift (±4 px) for holographic glass depth.
        let px_off = (a.gaze.0 * 8.0).round() as i32;
        let py_off = (a.gaze.1 * 6.0).round() as i32;
        for gx in (330..950).step_by(31) {
            self.line(gx + px_off, 83, gx + px_off, 794, 0x02131c)
        }
        for gy in (83..795).step_by(31) {
            self.line(326, gy + py_off, 949, gy + py_off, 0x02131c)
        }
        self.arc(44, 38, 23., 0., TAU, accent);
        self.arc(44, 38, 17., 0., TAU, EDGE);
        self.label(24, 22, 40, "A", 22, ICE, DT_CENTER);
        self.label(82, 8, 240, "A R A N I", 24, 0xe5ffff, 0);
        self.label(82, 40, 275, "01   /   PERSONAL AI SYSTEM", 12, DIM, 0);
        self.line(16, 73, 1384, 73, EDGE);
        self.fill(518, 18, 216, 39, 0x03212c);
        // Pulsing status dot inside the header status pill.
        let t_dot = (GetTickCount64() % 3_600_000) as f32 * 0.004;
        let dot_col = if a.online {
            lerp_rgb(dim_rgb(accent, 0.45), if a.busy { AMBER } else { GREEN }, t_dot.sin() * 0.5 + 0.5)
        } else {
            AMBER
        };
        self.fill(532, 34, 7, 7, dot_col);
        self.label(
            531,
            25,
            195,
            &a.status,
            15,
            if a.online { GREEN } else { AMBER },
            DT_CENTER,
        );
        let mut now = zeroed();
        GetLocalTime(&mut now);
        self.label(
            1124,
            7,
            134,
            &format!("{:02}:{:02}:{:02}", now.wHour, now.wMinute, now.wSecond),
            23,
            ICE,
            DT_RIGHT,
        );
        self.label(
            1124,
            40,
            134,
            &format!("{:02}  /  {:02}  /  {}", now.wDay, now.wMonth, now.wYear),
            12,
            DIM,
            DT_RIGHT,
        );
        self.panel(16, 88, 292, 246, "SYSTEMS", "LIVE", accent);
        for (i, name) in ["CPU", "MEMORY", "GPU", "DISK"].iter().enumerate() {
            let x = 91 + (i % 2) as i32 * 142;
            let y = 171 + (i / 2) as i32 * 103;
            let v = a.metrics.gauges[i];
            let level = a.gauge_disp[i].clamp(0.0, 100.0);
            // Anti-aliased GDI+ circular gauge arcs with soft outer glow halo.
            let gcol = if level >= 85.0 { AMBER } else { accent };
            self.aa_arc(x, y, 41.5, 2.3, 7.13, 4.0, 210, EDGE);
            if level > 0.5 {
                self.aa_arc(x, y, 41.5, 2.3, 2.3 + 4.83 * level / 100., 8.0, 65, gcol);
                self.aa_arc(x, y, 41.5, 2.3, 2.3 + 4.83 * level / 100., 3.2, 245, gcol);
            }
            // Rotating subtle hairline ticks around each circular gauge.
            let g_rot = (GetTickCount64() % 3_600_000) as f32 * 0.0004 * if i % 2 == 0 { 1.0 } else { -1.0 };
            let tick_col = if level >= 85.0 { AMBER } else { dim_rgb(accent, 0.55) };
            for tk in 0..8 {
                let ang = g_rot + TAU * tk as f32 / 8.0;
                self.arc(x, y, 47.0, ang, ang + 0.09, tick_col);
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
        self.panel(16, 346, 292, 110, "WINDOWS", "", accent);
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
            accent,
        );
        let max = (*rates.iter().max().unwrap_or(&1)).max(1);
        for (i, p) in rates.windows(2).enumerate() {
            let x = 296 - ((rates.len() - i - 1) * 267 / 59) as i32;
            let y1 = 548 - (p[1] * 39 / max) as i32;
            self.fill(x, y1, 4, (548 - y1).max(0), dim_rgb(accent, 0.24));
            self.line(
                x,
                548 - (p[0] * 39 / max) as i32,
                x + 5,
                y1,
                accent,
            )
        }
        self.panel(16, 573, 292, 105, "STATUS", "", accent);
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
        self.panel(16, 690, 292, 110, "TASKS", "RECENT", accent);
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
            self.panel(x, 88, 625, 656, a.sheet, "", accent);
            self.line(x + 16, 621, x + 605, 621, EDGE);
            if let Some(viewer) = &a.media {
                viewer.paint(self);
                self.label(x + 16, 694, 590, &viewer.status(), 14, ICE, DT_CENTER);
            }
            RestoreDC(self.dc, save);
        }
        let comm_accent = lerp_rgb(accent, ICE, a.comm_flash);
        self.panel(969, 88, 415, 488, "COMMUNICATIONS", "LOG", comm_accent);
        self.draw_chat_cards(a);
        let cmd_accent = if a.input_focused { ICE } else { accent };
        self.panel(969, 588, 415, 212, "COMMAND", "INPUT", cmd_accent);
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn color_helpers_clamp_and_blend() {
        assert_eq!(dim_rgb(0x00d4ff, 0.0), 0x000000);
        assert_eq!(dim_rgb(0x00d4ff, 1.0), 0x00d4ff);
        assert_eq!(lerp_rgb(0x000000, 0xffffff, 0.0), 0x000000);
        assert_eq!(lerp_rgb(0x000000, 0xffffff, 1.0), 0xffffff);
        let mid = lerp_rgb(0x000000, 0xff0000, 0.5);
        assert!(((mid >> 16) & 0xff) >= 127 && ((mid >> 16) & 0xff) <= 128);
    }

    #[test]
    fn ease_out_cubic_bounds_and_monotonic() {
        assert_eq!(ease_out_cubic(0.0), 0.0);
        assert_eq!(ease_out_cubic(1.0), 1.0);
        assert!(ease_out_cubic(0.5) > 0.5);
        assert_eq!(ease_out_cubic(2.0), 1.0);
    }
}
