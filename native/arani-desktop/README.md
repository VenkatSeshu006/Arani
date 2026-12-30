# Arani Desktop for Windows x64

From the Arani root run `.\Start-Arani-Desktop.ps1`. This builds the client if missing and reuses the local Arani API or starts the existing Python gateway from the project's virtual environment. Closing this window leaves the shared gateway running. Use `-ClientOnly` to skip server startup and health validation, or `-Build` to rebuild the release.

The compiled client is `native\arani-desktop\target\release\arani-desktop.exe`. It can be started directly when the gateway is already running. It reads an optional `ARANI_API_TOKEN` from its environment and connects only to 127.0.0.1 on port 8765. Use the same token as the gateway. The application displays recent task prompts and local window titles, so take care when sharing your screen.

## Controls

Use the tabs beneath the hologram to open a workspace. Choose **Close** or press **Esc** to return. The middle view changes while the command input and communications log stay available. **Tab** moves between controls and **Enter** activates a focused button.

| View | What you can do |
|---|---|
| Windows | Select a tile to restore and focus an open window. Page through up to 60 visible windows using the arrow in the header. Windows can deny a focus change. |
| Tasks | Step through the latest 25 tasks, review results and activity, and refresh the list. Running tasks refresh automatically. Enter an instruction below a running task and choose **Steer**. Confirm cancellation or checkpoint resumption. The gateway may decline an unsafe retry. **To Draft** prepares the task prompt for review. |
| Routines | Inspect reminders, scheduler jobs and topic watches. **Pause** and **Resume** apply to scheduler jobs. **Remove** cancels a job or removes a local rule. Enter a startup message, idle minutes and message, or a news topic. **Timed** puts a reminder in the draft for review and sending. |
| Brief | Refresh the local daily briefing, copy displayed text, or inspect gateway diagnostics and network statistics. |
| Models | Cycle through provider preferences and choose **Apply**. Cycle through model roles, enter a model ID and choose **Save Model**. **Available** lists gateway models. **Current** shows saved preferences. Confirm changes and restart the shared gateway. This does not enable cloud access or handle credentials. |
| Clip | **Read Text** explicitly reads clipboard text for local preview. Create a draft for review, summary or translation. **Clear View** leaves the Windows clipboard unchanged. |
| Quiz | Answer A, B or C, review feedback, then select **Next**. Restart or switch back to the built-in set. For new questions, type a topic and confirm **Generate** to send it to the configured model. Model answers can be incorrect. |
| Media | Open or drop a local image or video. Pictures fit the panel. Video controls include playback, ten-second seeking, mute and elapsed time. Supported containers include MP4, M4V, MOV, AVI and WMV, subject to Windows Media Foundation codecs. PNG, JPEG, BMP, GIF and TIFF use GDI+ with a 64-megapixel limit. GIFs show a still frame. Leaving the panel stops playback. |
| Setup | Adjust Windows appearance, volume, brightness or wallpaper. Preview Desktop organization, organize, inspect history or undo the last local action. |
| Controls | Open the top drawer for HUD selection, fullscreen, routing, pending approvals, network history, settings and command help. |

- **Enter** sends a prompt. **Shift + Enter** inserts a line. **Interrupt** requests cancellation. Closing the app leaves server work running.
- **HUD mode** switches between the face and reactor. **F11** toggles fullscreen.
- Approvals can belong to another task on the gateway. Check the details before choosing Yes or No. Cancel leaves the decision pending. Open Controls → Approvals to review again. Oversized requests require the browser approval view.
- Drop UTF-8 text, code or data files up to 24 KB into an empty draft. PDF, DOCX and PPTX use the local reader for files up to 10 MB. Document previews are limited to 20,000 characters. Review the draft before sending.
- Network history shows up to 300 samples and session totals across active adapters. Virtual adapters can count traffic twice. The GPU gauge uses Windows performance counters where available.
- The client stores a session ID and up to eight task IDs under `%LOCALAPPDATA%\Arani\native-session.txt`. On restart it reads previous results and resumes polling the latest unfinished task. It never resubmits automatically. Close the app and rename that file to start a fresh session. Server history is separate.

### Commands

Enter one command at a time. The local controls use the Arani checkout and Python environment. Keep the executable in the release directory.

| Command | Effect |
|---|---|
| `/help`, `/brief`, `/apps code editor` | Show commands, a daily summary or installed app matches. |
| `/steer focus on chapter seven` | Queue a follow-up for the next agent turn. |
| `/routines`, `/pause ID`, `/resume ID`, `/cancel ID` | Inspect shared scheduler jobs and manage pending or paused jobs by full ID. |
| `/startup check calendar`, `/idle 15 take a break`, `/forget 1` | Create Desktop launch or idle reminders or remove a rule by number. |
| `/watch lunar missions`, `/topics`, `/unwatch lunar missions` | Subscribe, list or remove topics. Watched topics go to news search every 30 minutes. New URLs appear in the log. |
| `/models`, `/model chat model-id` | Inspect or update a shared config.yaml role. Roles are chat, task and embedding. Restart the gateway to apply. |
| `/preview`, `/organize` | Preview or group recognized Desktop files into Images, Documents, Media and Archives. |
| `/move`, `/copy`, `/trash old.txt` | Move or copy using the syntax below. Trash moves files into Arani Trash on the Desktop. |
| `/volume 40`, `/brightness 60`, `/theme dark`, `/wallpaper photo.jpg` | Change multimedia output level, supported panel brightness, Windows app theme or wallpaper. Use Desktop-relative image paths. |
| `/rollback notes.txt` | Reverse the latest workspace checkpoint for this file relative to workspace/projects. |
| `/history`, `/undo` | Inspect both histories or reverse one journaled Desktop file or setting change. Organization is reversed one file at a time. Newer edits and occupied paths block reversal. |

```text
/copy notes.txt | Archive/notes.txt
/move draft.txt | final.txt
```

Local rules and Desktop changes use `data/native-controls.db`. The open client checks idle rules and topic watches once per minute. Native calendar reminders use the gateway. General automated jobs still need the scheduler worker. Workspace checkpoints and Desktop undo have separate histories.

The native Rust and Win32 interface runs without a browser. Live voice and camera remain deferred. The face reacts to pointer movement within the window and does not use a camera.

## Development

Use stable Rust with Visual Studio C++ Build Tools or install the GNU toolchain with `rustup toolchain install stable-x86_64-pc-windows-gnu --profile minimal`. In this directory run `cargo +stable-gnu test --locked` and `cargo +stable-gnu build --release --locked`. Omit the toolchain selector when using a configured MSVC environment.
