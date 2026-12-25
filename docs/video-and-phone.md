# Video and phone tools

## Local video editing

For fresh environments run uv sync --extra video from Arani. Paths are relative to the project workspace. Both tools require a new output filename on a filesystem supporting hard links.

**edit_video** accepts MP4, MOV, MKV, WebM or AVI. Example arguments

    {"relative_path":"interview.mp4","output_path":"excerpt.mp4","start_seconds":10,"end_seconds":120,"cut_silence":true}

The editor renders the first moving picture and optional first audio stream as H.264 and AAC. Start and end are seconds from the original start. Silence detection requires audio. Defaults are minimum_silence of 0.8 seconds, threshold_db of -40 and padding of 0.15 seconds on each edge. Actual silence cuts use a shared 30 fps and 48 kHz timeline. Extra streams, embedded captions, chapters and input metadata are dropped. Each FFmpeg pass has a 15-minute timeout.

**caption_video** creates an SRT file from the finished edit. Example arguments

    {"relative_path":"excerpt.mp4","output_path":"excerpt.srt"}

Up to two hours of audio are processed locally with Windows English speech recognition. Sections break at pauses near 55-second boundaries. Review the resulting subtitles for transcription errors. Empty transcripts and existing destinations produce an error.

## Phone sync

This separate HTTPS process requires security.allow_network to be enabled. It does not start automatically or open firewall ports. The default remains offline. Use a private network and a TLS certificate trusted by your phone for the PC address or DNS name. Keep the private key on the PC. From Arani with its Python environment active, substitute your own address and certificate paths.

    python -m integrations.phone_sync --host 192.168.1.20 --cert server.crt --key server.key

The PC displays a one-hour bearer token. Anyone with that token can add backlog titles and see the latest 200 Kanban card titles, IDs, statuses and update times. The bridge exposes no command execution, approvals, descriptions or file operations. Stop it with Ctrl+C to revoke access. Restarting generates a new token.

Copy only integrations/phone_client.py to a phone with Python 3. It uses the standard library. Run these commands on the phone, supplying the issuing CA certificate if needed.

    python phone_client.py add "Review the proposal"
    python phone_client.py sync https://192.168.1.20:8768 --ca issuer.crt
    python phone_client.py show

Enter the token at the prompt. It is not saved. Sync sends up to 50 queued titles and refreshes the offline snapshot. Repeat if the queue is longer. Retry after a lost connection using the same database. Reusing a task ID with a different title rejects the batch. Earlier revisions cannot replace newer cached data.

The local phone database ~/.arani-phone.db holds queued tasks and cached board data. Use one database per board. Stopping the PC bridge leaves the phone cache intact. Running the following command clears cached data and **discards unsent tasks**.

    python phone_client.py forget

No mobile UI, hosted relay or live interaction changes are included. Tests use an in-process HTTPS client and temporary databases. A physical handset, LAN and certificate installation still require device testing.
