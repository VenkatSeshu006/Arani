//! Native WinMM audio device enumeration, mic RMS test, and echo-protection helpers.
//! Zero external crates — links directly against Windows `winmm.dll`.

use std::ffi::c_void;
use std::mem::{size_of, zeroed};
use std::ptr::null_mut;

const WAVE_FORMAT_PCM: u16 = 1;
const WAVE_MAPPER: u32 = u32::MAX;
const CALLBACK_NULL: u32 = 0;

#[repr(C)]
#[derive(Clone, Copy)]
struct WaveFormatEx {
    w_format_tag: u16,
    n_channels: u16,
    n_samples_per_sec: u32,
    n_avg_bytes_per_sec: u32,
    n_block_align: u16,
    w_bits_per_sample: u16,
    cb_size: u16,
}

#[repr(C)]
struct WaveHdr {
    lp_data: *mut u8,
    dw_buffer_length: u32,
    dw_bytes_recorded: u32,
    dw_user: usize,
    dw_flags: u32,
    dw_loops: u32,
    lp_next: *mut WaveHdr,
    reserved: usize,
}

#[repr(C)]
struct WaveInCapsW {
    w_mid: u16,
    w_pid: u16,
    v_driver_version: u32,
    sz_pname: [u16; 32],
    dw_formats: u32,
    w_channels: u16,
    w_reserved1: u16,
}

#[repr(C)]
struct WaveOutCapsW {
    w_mid: u16,
    w_pid: u16,
    v_driver_version: u32,
    sz_pname: [u16; 32],
    dw_formats: u32,
    w_channels: u16,
    w_reserved1: u16,
    dw_support: u32,
}

#[link(name = "winmm")]
extern "system" {
    fn waveInGetNumDevs() -> u32;
    fn waveInGetDevCapsW(dev_id: usize, caps: *mut WaveInCapsW, size: u32) -> u32;
    fn waveOutGetNumDevs() -> u32;
    fn waveOutGetDevCapsW(dev_id: usize, caps: *mut WaveOutCapsW, size: u32) -> u32;
    fn waveInOpen(
        h_wave_in: *mut *mut c_void,
        u_device_id: u32,
        pwfx: *const WaveFormatEx,
        dw_callback: usize,
        dw_instance: usize,
        fdw_open: u32,
    ) -> u32;
    fn waveInPrepareHeader(h: *mut c_void, hdr: *mut WaveHdr, size: u32) -> u32;
    fn waveInAddBuffer(h: *mut c_void, hdr: *mut WaveHdr, size: u32) -> u32;
    fn waveInStart(h: *mut c_void) -> u32;
    fn waveInStop(h: *mut c_void) -> u32;
    fn waveInReset(h: *mut c_void) -> u32;
    fn waveInUnprepareHeader(h: *mut c_void, hdr: *mut WaveHdr, size: u32) -> u32;
    fn waveInClose(h: *mut c_void) -> u32;
}

fn cstr16(buf: &[u16]) -> String {
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end]).trim().to_string()
}

pub fn list_input_devices() -> Vec<String> {
    let mut out = Vec::new();
    unsafe {
        for id in 0..waveInGetNumDevs() {
            let mut caps: WaveInCapsW = zeroed();
            if waveInGetDevCapsW(id as usize, &mut caps, size_of::<WaveInCapsW>() as u32) == 0 {
                let name = cstr16(&caps.sz_pname);
                out.push(if name.is_empty() { format!("Mic #{id}") } else { name });
            }
        }
    }
    out
}

pub fn list_output_devices() -> Vec<String> {
    let mut out = Vec::new();
    unsafe {
        for id in 0..waveOutGetNumDevs() {
            let mut caps: WaveOutCapsW = zeroed();
            if waveOutGetDevCapsW(id as usize, &mut caps, size_of::<WaveOutCapsW>() as u32) == 0 {
                let name = cstr16(&caps.sz_pname);
                out.push(if name.is_empty() { format!("Speaker #{id}") } else { name });
            }
        }
    }
    out
}

pub fn rms_level(samples: &[i16]) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    let sum_sq: f64 = samples
        .iter()
        .map(|&s| {
            let v = s as f64 / 32768.0;
            v * v
        })
        .sum();
    let rms = (sum_sq / samples.len() as f64).sqrt() as f32;
    (rms * 3.5).clamp(0.0, 1.0)
}

pub fn apply_echo_guard(level: f32, speaker_active: bool, guard_on: bool) -> f32 {
    if guard_on && speaker_active {
        if level < 0.35 {
            0.0
        } else {
            (level * 0.5).clamp(0.0, 1.0)
        }
    } else {
        level.clamp(0.0, 1.0)
    }
}

pub fn run_mic_test(device_idx: Option<u32>, duration_ms: u64, on_level: impl Fn(f32)) -> Result<f32, String> {
    let fmt = WaveFormatEx {
        w_format_tag: WAVE_FORMAT_PCM,
        n_channels: 1,
        n_samples_per_sec: 16000,
        n_avg_bytes_per_sec: 32000,
        n_block_align: 2,
        w_bits_per_sample: 16,
        cb_size: 0,
    };
    let dev = device_idx.unwrap_or(WAVE_MAPPER);
    let mut handle: *mut c_void = null_mut();
    unsafe {
        if waveInOpen(&mut handle, dev, &fmt, 0, 0, CALLBACK_NULL) != 0 || handle.is_null() {
            return Err("Could not open selected microphone device.".into());
        }
        let chunk_samples = 1600usize; // 100 ms at 16 kHz
        let mut buf = vec![0i16; chunk_samples];
        let mut peak = 0.0f32;
        let steps = (duration_ms / 100).max(1);
        let _ = waveInStart(handle);
        for _ in 0..steps {
            let mut hdr = WaveHdr {
                lp_data: buf.as_mut_ptr() as *mut u8,
                dw_buffer_length: (buf.len() * 2) as u32,
                dw_bytes_recorded: 0,
                dw_user: 0,
                dw_flags: 0,
                dw_loops: 0,
                lp_next: null_mut(),
                reserved: 0,
            };
            if waveInPrepareHeader(handle, &mut hdr, size_of::<WaveHdr>() as u32) != 0 {
                break;
            }
            if waveInAddBuffer(handle, &mut hdr, size_of::<WaveHdr>() as u32) == 0 {
                std::thread::sleep(std::time::Duration::from_millis(110));
                let recorded = (hdr.dw_bytes_recorded as usize / 2).min(buf.len());
                let lvl = rms_level(&buf[..recorded]);
                if lvl > peak {
                    peak = lvl;
                }
                on_level(lvl);
            }
            let _ = waveInUnprepareHeader(handle, &mut hdr, size_of::<WaveHdr>() as u32);
        }
        let _ = waveInStop(handle);
        let _ = waveInReset(handle);
        let _ = waveInClose(handle);
        on_level(0.0);
        Ok(peak)
    }
}

pub fn device_report(input_idx: usize, output_idx: usize, echo_guard: bool) -> String {
    let ins = list_input_devices();
    let outs = list_output_devices();
    let mut lines = vec![
        format!(
            "AUDIO DEVICES\nEcho Guard: {}",
            if echo_guard { "ON (attenuates mic during speech)" } else { "OFF" }
        ),
        "\nINPUT (MICROPHONES)".to_string(),
    ];
    if ins.is_empty() {
        lines.push("  (none detected)".into());
    } else {
        for (i, name) in ins.iter().enumerate() {
            lines.push(format!("  {} [{i}] {name}", if i == input_idx % ins.len() { "▶" } else { " " }));
        }
    }
    lines.push("\nOUTPUT (SPEAKERS)".to_string());
    if outs.is_empty() {
        lines.push("  (none detected)".into());
    } else {
        for (i, name) in outs.iter().enumerate() {
            lines.push(format!("  {} [{i}] {name}", if i == output_idx % outs.len() { "▶" } else { " " }));
        }
    }
    lines.push("\nClick MIC TEST to sample live input and animate avatar lip-sync.".into());
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rms_level_scales_silence_and_loud_signal() {
        assert_eq!(rms_level(&[]), 0.0);
        assert_eq!(rms_level(&[0; 160]), 0.0);
        let loud = rms_level(&[12000, -12000, 12000, -12000]);
        assert!(loud > 0.8 && loud <= 1.0);
    }

    #[test]
    fn echo_guard_gates_low_feedback_while_speaking() {
        assert_eq!(apply_echo_guard(0.25, true, true), 0.0);
        assert!((apply_echo_guard(0.8, true, true) - 0.4).abs() < 1e-5);
        assert!((apply_echo_guard(0.25, false, true) - 0.25).abs() < 1e-5);
        assert!((apply_echo_guard(0.25, true, false) - 0.25).abs() < 1e-5);
    }
}
