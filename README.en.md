~/.config/rclone_gui/
├── profiles_v3.json      # ← Single configuration file (v3)
├── profiles.json         # ← Legacy v2 (read only for migration)
├── config.json           # ← Legacy v1 (read only for migration)
└── rclone_log_*.txt      # ← Manually saved logs



{
  "version": 3,
  "active_profile": "a1b2c3d4e5f6",
  "profiles": {
    "a1b2c3d4e5f6": {
      "name": "Photo Backup",
      "settings": { "source": "/home/pi/Pictures", "dest": "gdrive:Backup/Pictures", ... },
      "timer_enabled": true,
      "next_run_at": 1725000000.123,
      "sequence": ["u2u2u2u2u2u2", "u3u3u3u3u3u3"]
    }
  }
}




UUID = primary key (immutable).
name = user-editable field (Rename).
settings = flat dictionary with all GUI options.
timer_enabled / next_run_at = per-profile scheduler state.
sequence = list of UUIDs for the "Sequence" tab.
🧭 Usage Guide
1. Profile Bar (Top)
ComboBox: Instant switch between profiles (automatically saves the previous one).
New: Creates a profile by cloning the current settings.
Save: Writes current changes to the active profile.
Rename: Changes only the display name (UUID unchanged).
Delete: Removes a profile (forbidden if it is the last one).
Export/Import: Moves configurations between machines (supports JSON v1, v2, v3).
2. Source / Destination
Local: Opens native GTK file/folder picker.
Cloud: Opens Remote Browser (see below).
+ Add another: Adds paths separated by ; (multiple sources/destinations).
Auto Folder (Options): If enabled, creates dest/source_name/ subfolders for multiple source folders. For copyto/moveto, forces destination = folder + source filename.
3. Operations
Op	Description	Notes
bisync	Bidirectional sync	Requires --resync on the first run (Resync checkbox).
copy	Copies source → destination	Does not delete anything in destination.
sync	Makes destination = source	⚠ Deletes extra files in destination! Asks for confirmation.
move	Copies + deletes source	⚠ Deletes files from source! Asks for confirmation.
copyto	Single file → file path	Requires 1 source + 1 destination.
moveto	Single file → file path + delete	Same as above, deletes source.
4. Tabs (Notebook)
Options: Dry-run, Verbose (-v), No-traverse, Resync, Delete-after, Notify, Auto-folder.
Parameters: --bwlimit, --transfers, --checkers, --buffer-size, Extra args (e.g. --exclude "*.tmp" --drive-chunk-size 64M → parsed with shlex, supports quotes).
Timer: Enables scheduler for this profile. Sets interval (1–999) and unit (min/hours/days). Live countdown in the bottom-right corner.
Sequence: Lists all profiles. Check ➜ Order (Up/Down) ➜ Start Sequence. Option "Ask confirmation before each step".
5. Remote Browser ("Cloud" Button)
Browses remotes rclone listremotes → rclone lsf.
Double-click or Explore on a folder/remote.
Up / Refresh toolbar.
New folder → rclone mkdir.
Select:
Folder mode (default): returns remote:path/.
File mode (copyto/moveto): shows files, returns remote:path/file.ext.
6. Transfer & Log
Start → Validates input → Launches rclone --progress thread.
Live Parsing: Intercepts \r (same-line update) and \n (complete line).
"Current file" label updated on every \r.
Log writes only final lines (\n) → no spam.
Progress bar: Aggregates % across all jobs (sources × destinations).
Stop → SIGTERM → SIGKILL after 5s.
Finish: Notification + Dialog + Urgency hint.
7. System Tray
Left click → Show/Hide window.
Menu → Open Log / Quit.
Closing window (X) → Minimizes to tray (does not exit).
Quit from tray menu → Closes everything (saves config).
⚙️ Scheduler vs Sequence: Which One to Use?
Scheduler (Timer Tab)	Sequence (Sequence Tab)
Trigger	Automatic (time-based)	Manual ("Start Sequence" button)
Scope	Per-profile (each has its own timer)	Global (list of checked profiles)
Execution	Background, even if GUI is hidden/closed to tray	Foreground, GUI visible, step-by-step
Destructive Operations	Blocked (sync, move, moveto log a warning and skip)	Allowed (asks confirmation at each step if checked)
Use case	"Photo Backup every 30 min", "Sync Docs every night"	"Full weekly backup: Photos → Docs → Config"
🐛 Troubleshooting
Symptom	Cause / Solution
Tray icon does not appear (Wayland)	Missing gir1.2-ayatanaappindicator3-0.1. Install and restart session.
"No terminal found" when clicking Config	Install lxterminal or gnome-terminal, etc.
Error "rclone not found"	sudo apt install rclone or download binary to /usr/local/bin.
File progress does not move / "File: —"	rclone is not emitting --progress (old version?). Update rclone (rclone selfupdate).
Extra args with spaces do not work	v3 uses shlex.split(): write --exclude "*.log" (with quotes), not --exclude *.log.
Scheduler does not start	1. Does the profile have timer_enabled: true? 2. Is the operation copy/bisync/copyto? (sync/move blocked). 3. No other transfer running (is_running).
Profile does not save	Check ~/.config/rclone_gui/ permissions. Log shows "Unable to save v3 profiles: ...".
📝 Changelog v3 (Unified)
Core: Merged v1 (path robustness, file browser, sequence, export/import) + v2 (UUID, per-profile scheduler, migration, destructive confirmations).
Parsing: Rewrote stdout bytes read loop + unified, optimized \r/\n regex.
Profiles: Single v3 structure, automatic v1/v2 → v3 migration, UUID keys, per-profile sequence.
Scheduler: GLib.timeout_add_seconds(5, tick) scans all profiles, absolute next_run_at, automatic active profile switch + post-switch start via idle_add.
UI: Compact profile bar (New/Save/Rename/Delete/Export/Import), timer countdown for active profile.
Safety: ask_yes_no dialogs for sync/move/moveto before start_transfer(). Scheduler blocks them.
Extra Args: shlex.split() to support quotes/spaces.
Dry-run: Checkbox persisted in profile (missing in v2).
Log: 800x500 window, [HH:MM:SS] timestamps, 5000-line rotation, save with timestamped filename.
📄 License
MIT License — Use, modify, distribute freely.

Disclaimer: sync and move delete data. Always test with Dry-run enabled. The author is not responsible for data loss.
```[cite: 1]

---

## `README.en.md`

```markdown
# Rclone GUI v3 — GTK3 + System Tray + Multi-Profile + Scheduler

Graphical interface for **rclone** written in Python 3 / GTK3, designed for Raspberry Pi and Linux desktops.
Combines the best features of previous versions (v1 "Claude" and v2 "Profiles") into a single robust tool.

---

## ✨ Key Features

| Area | Details |
| :--- | :--- |
| **🖥 Interface** | Tabbed layout (Options, Parameters, Timer, Sequence), detailed progress bar, live *current file*, dockable log. |
| **📦 Multi-UUID Profiles** | Each profile has a unique UUID + editable name. Settings, timer, and sequence are **saved per profile**. |
| **🔄 Automatic Migration** | On first launch, imports from `config.json` (v1), `profiles.json` (v2), or creates an empty profile. |
| **⏰ Independent Scheduler** | Each profile has its own timer (minutes/hours/days). The internal daemon (5s tick) scans **all** profiles and starts any expired one (automatic switch), even if the GUI is on another profile or hidden in the tray. |
| **🔗 Manual Sequence** | "Sequence" tab: order profiles (drag via up/down), check which ones to run, optional "ask confirmation". Useful for chained *on-demand* backups. |
| **☁ Full Cloud Browser** | Browse remotes with `rclone lsf`, create folders (`mkdir`), **select single files** for `copyto`/`moveto`, navigate up/down, refresh. |
| **📥 `\r`/`\n` Output Parsing** | Reads `stdout` in **bytes mode**, properly splitting on carriage return (`\r`) and newline (`\n`). The "Current file" label updates in real time during transfers. |
| **🛡 Safety** | Explicit confirmation for `sync` (deletes destination) and `move`/`moveto` (deletes source). Blocks automatic scheduler starts for destructive operations. |
| **🔔 Notifications** | `notify-send` (libnotify) + window urgency hint + modal dialog at the end of a job. |
| **💾 JSON Export/Import** | Backup/restore profiles (v3, v2, v1) from a single portable file. |
| **🖱 System Tray** | AppIndicator3 (Ayatana/Ubuntu, KDE, XFCE) + `Gtk.StatusIcon` fallback. Hide/Show, Log, Quit. |

---

## 📋 Requirements

| Component | Notes |
| :--- | :--- |
| **Python** | ≥ 3.7 |
| **GTK3** | `python3-gi`, `gir1.2-gtk-3.0` |
| **AppIndicator** | `gir1.2-appindicator3-0.1` **OR** `gir1.2-ayatanaappindicator3-0.1` (recommended on Ubuntu 22.04+/KDE) |
| **rclone** | ≥ 1.50 (in `PATH`) |
| **notify-send** | `libnotify-bin` (for desktop notifications) |
| **Terminal** | One of: `lxterminal`, `gnome-terminal`, `xfce4-terminal`, `konsole`, `tilix`, `kitty`, `alacritty`, `xterm`... (for the "Config" button) |

### Installing dependencies (Debian/Ubuntu/Raspberry Pi OS)
```bash
sudo apt update && sudo apt install \
  python3-gi gir1.2-gtk-3.0 \
  gir1.2-ayatanaappindicator3-0.1 \
  rclone libnotify-bin \
  lxterminal   # or your preferred terminal