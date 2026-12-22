use std::env;
use std::io::{self, Read};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

const VERSION: &str = "0.1.0";

fn escape_json(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 8);
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out
}

fn strip_html_to_text(html: &str) -> String {
    let mut out = String::with_capacity(html.len() / 2);
    let bytes = html.as_bytes();
    let mut i = 0;
    let mut in_tag = false;
    let mut skip_tag: Option<&'static str> = None;
    let mut last_space = true;

    while i < bytes.len() {
        if let Some(end_tag) = skip_tag {
            if bytes[i] == b'<' && html[i..].to_ascii_lowercase().starts_with(end_tag) {
                skip_tag = None;
                in_tag = true;
            }
            i += 1;
            continue;
        }
        let ch = html[i..].chars().next().unwrap();
        let clen = ch.len_utf8();
        if ch == '<' {
            let lower = html[i..].get(..16).unwrap_or(&html[i..]).to_ascii_lowercase();
            if lower.starts_with("<script") {
                skip_tag = Some("</script>");
            } else if lower.starts_with("<style") {
                skip_tag = Some("</style>");
            } else {
                in_tag = true;
            }
        } else if ch == '>' && in_tag {
            in_tag = false;
            if !last_space {
                out.push(' ');
                last_space = true;
            }
        } else if !in_tag {
            if ch.is_whitespace() {
                if !last_space {
                    out.push(' ');
                    last_space = true;
                }
            } else {
                out.push(ch);
                last_space = false;
            }
        }
        i += clen;
    }
    out.trim().to_string()
}

#[cfg(windows)]
mod win_job {
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    type Handle = *mut core::ffi::c_void;

    #[repr(C)]
    struct BasicLimitInfo {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: u32,
        affinity: usize,
        priority_class: u32,
        scheduling_class: u32,
    }

    #[repr(C)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    struct ExtendedLimitInfo {
        basic_limit_information: BasicLimitInfo,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: u32 = 9;
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x2000;

    extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *const core::ffi::c_void, lp_name: *const u16) -> Handle;
        fn SetInformationJobObject(h_job: Handle, info_class: u32, lp_info: *const core::ffi::c_void, cb_info: u32) -> i32;
        fn AssignProcessToJobObject(h_job: Handle, h_process: Handle) -> i32;
        fn CloseHandle(h_object: Handle) -> i32;
    }

    pub struct JobGuard(Handle);

    impl JobGuard {
        pub fn attach(child: &Child) -> Option<Self> {
            unsafe {
                let job = CreateJobObjectW(core::ptr::null(), core::ptr::null());
                if job.is_null() {
                    return None;
                }
                let mut info: ExtendedLimitInfo = core::mem::zeroed();
                info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    job,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    &info as *const _ as *const core::ffi::c_void,
                    core::mem::size_of::<ExtendedLimitInfo>() as u32,
                );
                if ok == 0 || AssignProcessToJobObject(job, child.as_raw_handle() as Handle) == 0 {
                    CloseHandle(job);
                    return None;
                }
                Some(Self(job))
            }
        }
    }

    impl Drop for JobGuard {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe {
                    CloseHandle(self.0);
                }
            }
        }
    }
}

fn parse_run_args(args: &[String]) -> Result<(u64, &[String]), &'static str> {
    let mut timeout_secs = 30u64;
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--timeout" && i + 1 < args.len() {
            timeout_secs = args[i + 1].parse::<u64>().unwrap_or(30).clamp(1, 300);
            i += 2;
        } else if args[i] == "--" {
            return if i + 1 < args.len() {
                Ok((timeout_secs, &args[i + 1..]))
            } else {
                Err("Missing command after --")
            };
        } else {
            return Ok((timeout_secs, &args[i..]));
        }
    }
    Err("Missing command to execute")
}

fn cmd_run(args: &[String]) -> i32 {
    let (timeout_secs, cmd_parts) = match parse_run_args(args) {
        Ok(v) => v,
        Err(msg) => {
            println!("{{\"returncode\":2,\"stdout\":\"\",\"stderr\":\"{}\",\"timed_out\":false,\"job_isolated\":false}}", escape_json(msg));
            return 2;
        }
    };

    let mut child = match Command::new(&cmd_parts[0])
        .args(&cmd_parts[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
    {
        Ok(c) => c,
        Err(err) => {
            println!(
                "{{\"returncode\":127,\"stdout\":\"\",\"stderr\":\"{}\",\"timed_out\":false,\"job_isolated\":false}}",
                escape_json(&err.to_string())
            );
            return 127;
        }
    };

    #[cfg(windows)]
    let _job = win_job::JobGuard::attach(&child);
    #[cfg(windows)]
    let job_isolated = _job.is_some();
    #[cfg(not(windows))]
    let job_isolated = false;

    let deadline = Instant::now() + Duration::from_secs(timeout_secs);
    let mut timed_out = false;
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break Some(st),
            Ok(None) => {
                if Instant::now() >= deadline {
                    timed_out = true;
                    let _ = child.kill();
                    break child.wait().ok();
                }
                thread::sleep(Duration::from_millis(25));
            }
            Err(_) => break None,
        }
    };

    let mut stdout = String::new();
    let mut stderr = String::new();
    if let Some(mut out) = child.stdout.take() {
        let _ = out.read_to_string(&mut stdout);
    }
    if let Some(mut err) = child.stderr.take() {
        let _ = err.read_to_string(&mut stderr);
    }
    let code = if timed_out {
        124
    } else {
        status.and_then(|s| s.code()).unwrap_or(1)
    };

    println!(
        "{{\"returncode\":{},\"stdout\":\"{}\",\"stderr\":\"{}\",\"timed_out\":{},\"job_isolated\":{}}}",
        code,
        escape_json(&stdout),
        escape_json(&stderr),
        timed_out,
        job_isolated
    );
    code
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(|s| s.as_str()) {
        Some("health") => {
            println!("{{\"ok\":true,\"version\":\"{}\",\"platform\":\"{}\"}}", VERSION, env::consts::OS);
        }
        Some("extract-text") => {
            let mut input = String::new();
            let _ = io::stdin().read_to_string(&mut input);
            let text = strip_html_to_text(&input);
            println!("{{\"text\":\"{}\",\"char_count\":{}}}", escape_json(&text), text.len());
        }
        Some("run") => {
            std::process::exit(cmd_run(&args[1..]));
        }
        _ => {
            eprintln!("Usage: arani-guard <health|extract-text|run [--timeout N] -- cmd...>");
            std::process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_scripts_and_tags() {
        let html = "<html><head><script>alert(1)</script><style>body{}</style></head><body><h1>Arani</h1><p>Local   AI</p></body></html>";
        assert_eq!(strip_html_to_text(html), "Arani Local AI");
    }

    #[test]
    fn parses_run_timeout_and_command() {
        let args = vec!["--timeout".into(), "15".into(), "--".into(), "python".into(), "-V".into()];
        let (timeout, cmd) = parse_run_args(&args).unwrap();
        assert_eq!(timeout, 15);
        assert_eq!(cmd, &["python", "-V"]);
    }
}
