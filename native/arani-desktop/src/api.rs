use super::wide;
use serde_json::{json, Value};
use std::{
    ffi::c_void,
    ptr::{null, null_mut},
    sync::mpsc::{Receiver, RecvTimeoutError, Sender},
    time::Duration,
};
use windows_sys::Win32::Networking::WinHttp::*;

struct Handle(*mut c_void);
impl Handle {
    fn checked(p: *mut c_void) -> Result<Self, String> {
        if p.is_null() {
            Err("Gateway unavailable on 127.0.0.1:8765".into())
        } else {
            Ok(Self(p))
        }
    }
}
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            WinHttpCloseHandle(self.0);
        }
    }
}

pub(super) fn request(path: &str, body: Option<Value>) -> Result<Value, String> {
    let token = std::env::var("ARANI_API_TOKEN").unwrap_or_default();
    if token.chars().any(char::is_control) {
        return Err("Invalid API token".into());
    }
    let mut headers = "Content-Type: application/json\r\n".to_string();
    if !token.trim().is_empty() {
        headers += &format!("Authorization: Bearer {}\r\n", token.trim())
    }
    let verb = if body.is_some() { "POST" } else { "GET" };
    let data = body.map(|v| v.to_string()).unwrap_or_default();
    let n = data.len() as u32;
    unsafe {
        let session = Handle::checked(WinHttpOpen(
            wide("Arani Desktop").as_ptr(),
            WINHTTP_ACCESS_TYPE_NO_PROXY,
            null(),
            null(),
            0,
        ))?;
        WinHttpSetTimeouts(session.0, 1500, 2000, 5000, 15000);
        let conn = Handle::checked(WinHttpConnect(
            session.0,
            wide("127.0.0.1").as_ptr(),
            8765,
            0,
        ))?;
        let req = Handle::checked(WinHttpOpenRequest(
            conn.0,
            wide(verb).as_ptr(),
            wide(&format!("/api/v1/{path}")).as_ptr(),
            null(),
            null(),
            null(),
            0,
        ))?;
        let never = WINHTTP_OPTION_REDIRECT_POLICY_NEVER;
        if WinHttpSetOption(
            req.0,
            WINHTTP_OPTION_REDIRECT_POLICY,
            (&never as *const u32).cast(),
            4,
        ) == 0
            || WinHttpSendRequest(
                req.0,
                wide(&headers).as_ptr(),
                u32::MAX,
                if n == 0 { null() } else { data.as_ptr().cast() },
                n,
                n,
                0,
            ) == 0
            || WinHttpReceiveResponse(req.0, null_mut()) == 0
        {
            return Err("Gateway request failed. Check connection and task history.".into());
        }
        let mut code = 0u32;
        if WinHttpQueryHeaders(
            req.0,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            null(),
            (&mut code as *mut u32).cast(),
            &mut 4,
            null_mut(),
        ) == 0
        {
            return Err("Invalid response".into());
        }
        if code == 401 {
            return Err("Check ARANI_API_TOKEN".into());
        }
        if !(200..300).contains(&code) {
            return Err(format!("Gateway HTTP {code}"));
        }
        let mut bytes = Vec::new();
        loop {
            let mut buf = [0u8; 8192];
            let mut got = 0;
            if WinHttpReadData(req.0, buf.as_mut_ptr().cast(), 8192, &mut got) == 0 {
                return Err("Response interrupted".into());
            }
            if got == 0 {
                break;
            }
            bytes.extend_from_slice(&buf[..got as usize]);
            if bytes.len() > 8 * 1024 * 1024 {
                return Err("Response exceeds 8 MiB".into());
            }
        }
        serde_json::from_slice(&bytes).map_err(|_| "Invalid gateway JSON".into())
    }
}

pub enum Command {
    Send(String),
    Cancel,
    Refresh,
    Inspect(String),
    Resolve(String, bool),
    Steer(String, String),
}
pub enum Event {
    Health(String),
    Notice(String),
    Review(String, String),
    Current(Option<String>),
    Tasks(Vec<String>),
    Status(String),
    Restored(String, Option<(String, String)>),
    Done(String, String),
    Error(String, bool),
}
pub(super) fn answer(v: &Value) -> String {
    let r = &v["result"];
    for val in [
        &v["error"],
        r,
        &r["response"],
        &r["answer"],
        &r["output"],
        &r["message"],
        &r["text"],
        &r["final_answer"],
    ] {
        if let Some(s) = val.as_str().filter(|s| !s.is_empty()) {
            return s.into();
        }
    }
    if let Some(text) = v["messages"]
        .as_array()
        .and_then(|messages| messages.iter().rev().find(|m| m["role"] == "assistant"))
        .and_then(|m| m["content"].as_str())
    {
        return text.into();
    }
    if r.is_null() {
        v["status"].as_str().unwrap_or("No output").into()
    } else {
        r.to_string()
    }
}
pub(super) fn task_id(v: &Value) -> Result<String, String> {
    v["task_id"]
        .as_str()
        .filter(|s| {
            !s.is_empty()
                && s.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
        })
        .map(String::from)
        .ok_or("Invalid task identifier".into())
}
pub(super) fn panel_text(route: &str, data: &Value) -> String {
    let text = |key: &str| data[key].as_str().unwrap_or("—").to_owned();
    if route == "report" {
        let mut lines = vec![format!(
            "TASK  /  {}\n{}\n{} → {}\n\n{}",
            text("status").to_uppercase(),
            text("prompt"),
            text("created_at"),
            text("updated_at"),
            answer(data)
        )];
        if let Some(events) = data["events"].as_array() {
            lines.push(format!("\nACTIVITY  /  {} events", events.len()));
            for event in events.iter().rev().take(20).rev() {
                lines.push(format!(
                    "{}   {}",
                    event["timestamp"].as_str().unwrap_or(""),
                    event["type"]
                        .as_str()
                        .or_else(|| event["event_type"].as_str())
                        .unwrap_or("update")
                ));
            }
        }
        return lines.join("\n");
    }
    if route.starts_with("tasks?") {
        let mut lines = vec!["RECENT TASKS".to_string()];
        for task in data["tasks"].as_array().into_iter().flatten() {
            lines.push(format!(
                "{}   {}\n{}",
                task["status"].as_str().unwrap_or("").to_uppercase(),
                task["updated_at"].as_str().unwrap_or(""),
                task["prompt"].as_str().unwrap_or("")
            ));
        }
        return lines.join("\n\n");
    }
    if route == "models" {
        let mut lines = vec!["AVAILABLE MODELS\n/model chat|task|embedding model-id".to_string()];
        for model in data["models"].as_array().into_iter().flatten() {
            lines.push(format!(
                "{}   {}",
                model["role"].as_str().unwrap_or("available"),
                model["name"].as_str().unwrap_or("")
            ));
        }
        return lines.join("\n");
    }
    serde_json::to_string_pretty(data).unwrap_or_default()
}

pub(super) fn ongoing(state: &str) -> bool {
    matches!(
        state,
        "queued" | "planning" | "running" | "verifying" | "cancelling" | "awaiting_approval"
    )
}

fn approvals(
    tx: &Sender<Event>,
    shown: &mut std::collections::HashSet<String>,
) -> Result<(), String> {
    let pending = request("approvals", None)?;
    for item in pending["approvals"].as_array().into_iter().flatten() {
        let id = task_id(&json!({"task_id":item["id"]}))?;
        if shown.insert(id.clone()) {
            let _ = tx.send(Event::Review(
                id,
                serde_json::to_string_pretty(&item).unwrap_or_default(),
            ));
        }
    }
    Ok(())
}

// The last saved task is polled normally so an unfinished reply arrives once.
fn restored(task: &Value, include_reply: bool) -> Event {
    let prompt = task["prompt"].as_str().unwrap_or_default().to_owned();
    let reply = include_reply.then(|| (
        task["status"].as_str().unwrap_or_default().to_owned(),
        answer(task),
    ));
    Event::Restored(prompt, reply)
}

fn restore(path: &std::path::Path) -> (String, Vec<String>) {
    let saved = std::fs::read_to_string(path).unwrap_or_default();
    let mut ids = saved
        .lines()
        .filter_map(|s| task_id(&json!({"task_id":s})).ok());
    let session = ids
        .next()
        .filter(|s| s.starts_with("native-"))
        .unwrap_or_else(|| {
            format!("native-{}-{}", std::process::id(), unsafe {
                windows_sys::Win32::System::SystemInformation::GetTickCount64()
            })
        });
    (session, ids.take(8).collect())
}

pub fn worker(rx: Receiver<Command>, tx: Sender<Event>) {
    let folder = std::path::PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default())
        .join("Arani");
    let path = folder.join("native-session.txt");
    let (conversation, mut history) = restore(&path);
    let mut active = history.last().cloned();
    let mut restoring = !history.is_empty();
    let mut restore_prompt = restoring;
    let mut shown = std::collections::HashSet::new();
    let mut wait = 0;
    let mode = "auto".to_string();
    let mut notifications = std::time::Instant::now();
    loop {
        let cmd = rx.recv_timeout(Duration::from_millis(wait));
        if matches!(cmd, Err(RecvTimeoutError::Disconnected)) {
            break;
        }
        let result = (|| -> Result<(), String> {
            if restoring {
                request("health", None)?;
                for id in history.iter().rev().skip(1).rev() {
                    let event = match request(&format!("tasks/{id}"), None) {
                        Ok(task) => restored(&task, true),
                        Err(reason) => Event::Notice(format!("Could not restore task {id}: {reason}")),
                    };
                    let _ = tx.send(event);
                }
                restoring = false;
            }
            if notifications.elapsed().as_secs() >= 8 {
                notifications = std::time::Instant::now();
                if let Ok(result) = request(
                    &format!("native/{conversation}/notifications"),
                    Some(json!({})),
                ) {
                    for notice in result["notifications"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .filter_map(Value::as_str)
                    {
                        let _ = tx.send(Event::Notice(notice.into()));
                    }
                }
            }
            match &cmd {
                Ok(Command::Resolve(id, approved)) => {
                    shown.remove(id);
                    request(
                        &format!("approvals/{id}/resolve"),
                        Some(json!({"approved":approved})),
                    )?;
                    let _ = tx.send(Event::Notice("Decision recorded.".into()));
                }
                Ok(Command::Steer(id, text)) => {
                    if active.as_ref() != Some(id) {
                        let _ = tx.send(Event::Notice("Previous task ended.".into()));
                        return Ok(());
                    }
                    request(
                        &format!("tasks/{id}/steer"),
                        Some(json!({"instruction":text})),
                    )?;
                    let _ = tx.send(Event::Notice("Queued for the next agent turn.".into()));
                }
                Ok(Command::Inspect(route)) => {
                    if route == "approvals" {
                        shown.clear();
                        approvals(&tx, &mut shown)?;
                        if shown.is_empty() {
                            let _ = tx.send(Event::Notice("No pending approvals.".into()));
                        }
                    } else {
                        let url = if route == "report" {
                            format!("tasks/{}", history.last().ok_or("No task yet")?)
                        } else {
                            route.clone()
                        };
                        match request(&url, None) {
                            Ok(value) => {
                                let _ = tx.send(Event::Notice(panel_text(route, &value)));
                            }
                            Err(reason) => {
                                let _ = tx.send(Event::Notice(reason));
                            }
                        }
                    }
                }
                Ok(Command::Send(prompt)) => {
                    if active.is_some() {
                        let _ = tx.send(Event::Notice("Task already running.".into()));
                        return Ok(());
                    }
                    let response = request(
                        "chat",
                        Some(json!({"prompt":prompt,"mode":mode,"conversation_id":conversation})),
                    )?;
                    let id = task_id(&response)?;
                    history.push(id.clone());
                    if history.len() > 8 {
                        history.remove(0);
                    }
                    active = Some(id);
                    if std::fs::create_dir_all(&folder)
                        .and_then(|_| {
                            std::fs::write(
                                &path,
                                format!("{}\n{}", conversation, history.join("\n")),
                            )
                        })
                        .is_err()
                    {
                        let _ = tx.send(Event::Notice("Unable to save session IDs.".into()));
                    }
                }
                Ok(Command::Cancel) => {
                    if let Some(id) = &active {
                        request(&format!("tasks/{id}/cancel"), Some(json!({})))?;
                    }
                }
                _ => {}
            }
            if let Some(id) = &active {
                let v = match request(&format!("tasks/{id}"), None) {
                    Err(e) if e == "Gateway HTTP 404" => {
                        active = None;
                        restore_prompt = false;
                        let _ = tx.send(Event::Done(
                            "failed".into(),
                            "Task no longer available. Check history before resubmitting.".into(),
                        ));
                        return Ok(());
                    }
                    other => other?,
                };
                let state = v["status"].as_str().ok_or("Missing task state")?;
                if restore_prompt {
                    let _ = tx.send(restored(&v, false));
                    restore_prompt = false;
                }
                if ongoing(state) {
                    let _ = tx.send(Event::Current(active.clone()));
                    if state == "awaiting_approval" {
                        approvals(&tx, &mut shown)?;
                    }
                    let _ = tx.send(Event::Status(state.to_uppercase()));
                    return Ok(());
                }
                active = None;
                let _ = tx.send(Event::Done(state.into(), answer(&v)));
            }
            let h = request("health", None)?;
            if !h["model_initialized"].is_boolean() {
                return Err("Unexpected gateway".into());
            }
            let _ = tx.send(Event::Health(
                h["model"].as_str().unwrap_or("Local gateway").into(),
            ));
            let tasks = request("tasks?limit=3", None)?;
            let _ = tx.send(Event::Tasks(
                tasks["tasks"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|v| {
                        format!(
                            "{}   {}",
                            v["status"].as_str().unwrap_or("?").to_uppercase(),
                            v["prompt"]
                                .as_str()
                                .unwrap_or("")
                                .split_whitespace()
                                .collect::<Vec<_>>()
                                .join(" ")
                        )
                    })
                    .collect(),
            ));
            Ok(())
        })();
        if let Err(e) = result {
            let event = if e.starts_with("Gateway HTTP 4")
                && matches!(
                    cmd,
                    Ok(Command::Steer(..)
                        | Command::Resolve(..)
                        | Command::Inspect(..)
                        | Command::Cancel)
                ) {
                Event::Notice(format!(
                    "Request rejected ({e}). Refresh to see current state."
                ))
            } else {
                Event::Error(e, active.is_some())
            };
            if tx.send(event).is_err() {
                break;
            }
        }
        wait = if active.is_some() { 1000 } else { 8000 };
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reports_skip_raw_payloads() {
        let t = json!({"prompt":"Request","result":"Answer","events":[{"type":"tool","data":"internal"}]});
        let report = panel_text("report", &t);
        assert!(report.contains("Request") && report.contains("Answer") && report.contains("tool"));
        assert!(!report.contains("internal"));
    }
    #[test]
    fn restoration_leaves_the_last_reply_to_polling() {
        let task = json!({"prompt":"one\ntwo","status":"completed","result":"answer"});
        assert!(matches!(restored(&task, true),
            Event::Restored(p, Some((s, a))) if p == "one\ntwo" && s == "completed" && a == "answer"));
        assert!(matches!(restored(&task, false),
            Event::Restored(p, None) if p == "one\ntwo"));
    }
    #[test]
    fn approval_is_pending() {
        assert!(ongoing("awaiting_approval"));
        assert!(!ongoing("completed"));
        assert!(!ongoing("cancelled"));
    }
    #[test]
    fn uses_last_assistant_message_when_result_is_structured() {
        let task = json!({"result":{"report":true},"messages":[
            {"role":"assistant","content":"initial"},
            {"role":"assistant","content":"final"},
            {"role":"user","content":"draft"}
        ]});
        assert_eq!(answer(&task), "final");
    }
    #[test]
    fn responses() {
        assert_eq!(answer(&json!({"result":{"response":"नमस्ते"}})), "नमस्ते");
        assert_eq!(answer(&json!({"error":"failed","result":"old"})), "failed");
    }
    #[test]
    fn ids() {
        assert!(task_id(&json!({"task_id":"../health"})).is_err());
        assert!(task_id(&json!({"task_id":"t-1"})).is_ok());
    }
}
