# ITACHI comparison for Arani

See [video and phone tools](video-and-phone.md) for usage. Live voice and interactive tours are deferred by request.

## Scope and evidence

The [inventory](itachi-inventory.csv) covers all 220 tracked reference paths, including hidden repository files. A static scan read 179 UTF-8 files and counted 169 Fact or Theory markers. The other 41 entries have byte counts only. Keyword hits are substring matches. The suggested Arani locations are filename-based starting points. Neither indicates that a feature works. The scan excludes untracked files, local credentials and generated outputs.

The detailed comparison below draws on the reference test behavior, selected implementations and Arani's existing modules. The checks below distinguish Arani regression coverage from reference-only behavior. ITACHI itself was not run. No ITACHI source, media, fonts, prompts or test fixtures were imported. The Windows shell, external providers, phone, hardware and live network delivery were not exercised.

## Implemented in Arani

- Chat reminders now use the same database as the worker and UI. The old arani_scheduler.sqlite3 file was absent here. Other installations should review old pending items before re-entering them. Automatically replaying stale reminders could send unexpected messages.
- Timer and reminder messages bypass the agent. A due reminder containing an instruction is plain text. A delay of at least one minute adds a late label. Failed channel receipts are recorded separately from task completion.
- Try "start a 45 second timer", "5 minute ka timer lagao", "remind me to go to lunch at 1 pm", "list my timers", "what reminders do I have?" or "cancel my timer". Multiple matches require the eight-character ID shown in the list. Listing shows up to 25 pending entries, scoped by channel and delivery target. Anonymous remote channels cannot manage reminders.
- At 15:10, "at 7" means 19:00. Use "at 07:00" for the next morning. An explicit past time today is refused. Tomorrow without a time retains the existing 09:00 default.
- The worker must be running. Polling and interactive work can delay processing. The worker reads the network setting at startup. Existing channel checks still apply. A saved job does not guarantee a push notification. CLI reminders print to the local console. No alarm sound or desktop popup was added. Failed sends are recorded without automatic resending.

## Additional changes and how to exercise them

| Arani surface | Behavior | Boundary |
|---|---|---|
| preview_work_capacity | Pass tasks with id, minutes, optional deadline and depends_on. Supply windows and busy as pairs of offset-aware ISO timestamps. Compare baseline with a delay in working minutes. | Single worker, up to 200 tasks. Earliest inherited deadline first. No calendar access or writes. A forecast is one feasible ordering, not proof of optimality. |
| find_workspace_files | A query such as "quarterly sales spreadsheet" ranks paths with minor spelling errors. It flags equal scores. | No file contents are read. First 5,000 filenames, up to 10 displayed. Search scope is the configured workspace. |
| knowledge_index | Explicitly index a workspace file ending in .chat.json. Each conversation must have a mapping and current_node. Only visible user and assistant text on the selected path is indexed. | Existing text size limit applies. Plain .json still uses generic indexing. Deleting an index entry leaves the original export intact. |
| transcribe_wav | Pass captions=true to return timed SRT text. The recognizer now reads multiple phrases. | Existing 60-second mono PCM limit. Uses local Windows speech recognition. No new audio file is created. |
| create_xlsx_workbook | Pass literal_text=true to keep imported strings beginning with an equals sign as cell text. | Existing formula behavior remains the default for compatibility. |
| Telegram gateway | Only delivered owner prompts receive a single-use response token. A replacement for the same ID invalidates the old token. Tokens expire at five minutes or process exit. Callback messages bypass chat. | A callback resolves an ID and decision. It does not independently authorize execution or resume a task. Poll duplicate suppression lasts for the daemon process. |
| MCP tool adapter | Bind tool identity and schema during registration. Validate a snapshot and give the approval callback a separate copy. | The configured allowlist and trusted read-only policy still apply. |
| Local pairing store | unpair(channel, sender_id) removes persisted pairing and outstanding codes for that identity. | Explicit configuration allowlists are independent. This is a local API, not a remote phone service. |
| CRM inbox sync | Match the parsed address exactly. Store message identity with the incoming activity and deduplicate in one database transaction. | No message body or outgoing email is added. If Message-ID is absent, use sender, subject and date. The sender header alone does not establish authenticity. |
| Device controls | Both microphone paths share a nonblocking lock. Window capture checks the current title and native handle when available after focusing. | In-process concurrency only. Window focus can still change after the check. |
| Heartbeat | Suppress an unchanged brief until signals clear, content changes or the user forces a briefing. | Per instance. A rejected delivery can be retried. |
| Scheduler | Wait one interval before a new recurring chat reminder or UI interval task. Clarify untimed reminders. Reject invalid 12-hour clock values. | Timer processing requires the running worker. UI schedule creation still creates tasks. Chat reminders remain literal data. |

## Reference test coverage map

The counts cover all 169 test declarations across the 12 reference suites. These are review groups, **not** a count of features implemented or tests ported. Paths in the last column are Arani tests. The reference-only column records behaviors outside this implementation.

| ITACHI suite | Count | Arani comparison | Reference-only or unverified here | Arani checks |
|---|---:|---|---|---|
| Chat | 4 | Selected conversation path, untrusted text, malformed graph rejection, local deletion, MCP consent | Additional archive formats and cross-assistant sharing | test_knowledge.py, test_mcp_integration.py |
| Command | 7 | Exact answers, duration parsing, ordered checks, clarification on ambiguity | Complete voice paraphrase and visual routing corpus | test_exact_answers.py, test_frontdoor.py, test_ordered_checks.py |
| Connector | 16 | Sender matching, duplicate message identity, local spreadsheet text, consent and network gates | Live OAuth refresh, calendar attendance, sponsorship details, publishing observations and external draft workflows | test_assistant_edges.py, test_cloud_policy_and_safety.py |
| Core | 32 | Dependencies, time windows, deadline impact, approvals, memory corrections, interruption and brief suppression | Adaptive estimates, payment verification, habit interventions and cross-device owner policy | test_work_capacity.py, test_planner.py, test_memory.py, test_channel_safety.py |
| Daily | 22 | Reminder lifecycle, workspace lookup, restrained action handling and evidence checks | General undo, recording-aware delivery, personalized defaults and private feed handling | test_frontdoor.py, test_assistant_edges.py, test_orchestrator_verification.py |
| Explainer | 7 | Source review, citation checks, report construction | Interactive synchronized tours, pause and pointing to active visual elements | test_research_workflow.py |
| LiveVoice | 19 | Microphone exclusion, offline recognition, constrained tool use | Continuous wake detection, duplex playback, lost-session recovery and device reconnection | test_assistant_edges.py, test_data_analysis.py |
| Media | 6 | Video trimming, silence cuts, time-coded captions, timing checks | Actual Windows speech recognition | test_video_edit.py, test_data_analysis.py |
| Phone | 4 | HTTPS task sync, offline snapshots, replay checks | Physical handset and hosted relay | test_phone_sync.py, test_channel_safety.py |
| Public | 15 | HTTPS cloud endpoints, local defaults, budgets, release asset checks | Provider-specific option negotiation and resumable model downloads | test_cloud_policy_and_safety.py, test_budget_and_governance.py |
| Service | 21 | Agent recovery, cancellation, loop limits, source approval, memory and execution receipts | Full provider failover matrix and native service behavior | test_agent_recovery.py, test_agent_loop_limits.py, test_arani_upgrade_approval.py |
| Sight | 16 | Workspace descriptions, tied matches, window focus revalidation and desktop controls | Live voice-driven targeting and overlay interaction | test_assistant_edges.py, test_desktop_automation_safety.py |

## Further product differences and acceptance criteria

The rows below retain the original comparison criteria, including items now covered above. They describe how to evaluate parity with ITACHI across the whole product. The tables above identify what this pass changed.

| Reference area | Arani starting point | Acceptance checks still open |
|---|---|---|
| Guardian, CoreTests | core/arani_approval.py, security/prompt_guard.py | Bind consent to actor, tool and exact arguments. Reject reuse, altered arguments, stale consent after restart and model-generated approval. Stop active work and block further dispatch until the owner resumes. |
| Assistant, ServiceTests | core/verification, core/loop_detector.py | Require a tool receipt for claims of completion. Preserve honest refusals. Hide raw tool syntax. Stop repeated calls and pause dependent steps after failure. |
| Reminders, DailyTests | core/scheduler, core/frontdoor.py | Test channel failures through the UI, duplicate inbound requests, undo of the latest creation, quiet periods during recording, explicit timezone changes, multiple commands and a missing time. Provide visible local notifications. |
| Connectors, Gmail, Google | core/oauth_connect.py, core/connector_sync.py | Distinguish configured from connected. Verify expiry recovery, rate-limit delays, duplicate imports, evidence for dates and amounts, draft-only actions and safe spreadsheet text. |
| Work, Planner | core/planner.py, core/kanban.py | Subtract accepted meetings from work hours. Detect dependency cycles. Preview a delay without saving it. Report affected deadlines and missing estimates. Compare estimated duration with actual time. |
| Awareness, Briefing | core/heartbeat.py | Group repeated prompts, respect breaks, recording and personal time, stop after repeated dismissals, and ground the briefing in current records. |
| Intents, CommandTests | core/frontdoor.py, core/exact_answers.py | Test English, Hindi and mixed phrasing. Split compound actions only when all parts resolve. Clarify ambiguous references. Keep units and names intact. |
| Chats, Memory, Events | memory/manager.py, core/evidence_ledger.py | Import only the selected chat branch with consent. Keep sources distinct from instructions. Test owner isolation, correction precedence, deletion of historical versions and duplicate events. |
| Brain, Cloud, PublicTests | core/llm.py, core/model_router.py, core/budget.py | Respect private-only routing during fallback. Remember unsupported provider options. Test exhausted budgets, partial outages, redacted errors and local commands with no model. |
| Audio, Live, Speech, Phonemes | tools/speech.py | Test one microphone owner, reconnect after device loss, interruption during playback, partial utterances, first-word retention, wake variants in both scripts and voice approval limits. |
| Hands, Sight, Eyes | tools/desktop_tools.py, tools/ocr_tools.py | Clarify tied window matches, invalidate stale screen references, time out hung windows, require consent before restoration and verify the result of a click. |
| Daily, Described | tools/filesystem.py, tools/file_recipes.py | Resolve approximate descriptions by type, location and name. Restrict search to authorized folders. Ask before choosing between close matches. |
| Research, Explain, extension | tools/research_workflow.py, tools/browser_intelligence.py | Ground each chapter in its source. Keep active-tab context separate from conversation. Expire pointers on close. Pause a spoken tour at the current item. Restrict local visual assets. |
| Media, Subtitles | tools/media_control.py | Distinguish player control from editing. Validate input, write a new file, split at pauses, preserve caption timing and test drift across many cuts. |
| Phone, cloud worker | integrations/channels | Test replay resistance, role boundaries, stale snapshots, pairing revocation and offline synchronization before exposing remote actions. |
| CLI, MCP, Pipe | integrations/mcp/server.py | Test minimal tool exposure, explicit opt-in, denied privileged calls and reconnect behavior. |
| Shell, Spatial, assets | ui, desktop | Evaluate independent reduced-motion feedback, readable long responses, focus restoration and distinct cue settings. Keep Arani's own visual identity. |
| Setup, Control, scripts, CI, labs | tools/package_release.py, benchmarks | Test clean install, offline startup, missing model diagnostics, device checks, long-session stability, release contents, notices and recovery after interrupted setup. |

## Regression coverage

The added cases in tests/test_frontdoor.py exercise the public message handler, temporary SQLite databases, a controlled clock and simulated channel receipts. The runtime test creates the real scheduler factory against a temporary root so changing only the chat database path fails the test. The selected suite also covers scheduler models, persistence, worker, engine, monitoring, retries, recovery, triggers, tools, adapter and existing routing tests.
