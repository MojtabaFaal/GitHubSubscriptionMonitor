# GitHub Subscription Monitor — version 1.0

A bilingual Windows desktop application for managing and monitoring V2Ray subscription files hosted on GitHub and GitHub Gist. The application version remains **1.0** until the project owner explicitly authorizes a version change.

## Features

- Choose File → Enter links manually (Ctrl+N), type or paste one URL per line and confirm with OK or Ctrl+Enter. Clipboard import and Open file remain available.
- Normalize GitHub `blob`, `raw`, `refs/heads`, and `refs/tags` URLs to canonical RAW links.
- Open a TXT document as the authoritative subscription list. Empty documents are supported. The document stores exactly one RAW URL per line.
- Persist each addition, deletion, and sort immediately to the active TXT document; restore the last document and saved sort order on the next launch.
- Display 12 columns: row number, selection-linked checkbox, owner, repository, file name, RAW, format, last update, relative age, line count, file size, and description. The separate GitHub page-link column is removed; the RAW column is immediately after File name and uses a small 🔗 icon.
- A single click on an Owner, Repository, File name, or RAW cell opens that corresponding GitHub destination. Hovering a link changes its color, makes it slightly bold, and switches the pointer to a hand. Double-clicking an ordinary row no longer opens a link by itself.
- Filter only by Owner, Repository, and File name. Sort by clicking any table heading. A row's checkbox always mirrors its native highlight/selection state; there is no separate checkbox state.
- Native multi-selection: click for one row, Ctrl+Click for non-adjacent rows, Shift+Click and Shift+Arrow (Up/Down, Home/End) for a range, and Space to toggle the focused row. Every selected/highlighted row is checked automatically; deselecting it clears its checkmark. Right-clicking an already-selected row preserves the selected group.
- Context actions can test the current row, selected rows, or every row in the table. The menu is right-aligned/right-anchored in Persian and left-aligned/left-anchored in English; shortcut labels appear at the beginning of each command.
- Help → **Keyboard shortcuts** lists the table and Add Link dialog shortcuts: `Ctrl+A` select all visible rows, `Ctrl+C` copy selected RAW URLs, `Ctrl+Shift+C` copy every RAW URL, `Delete` delete selected rows, `Ctrl+Shift+Delete` delete all rows, `F5` check selected rows or all when nothing is selected, `Ctrl+R` check all, `Ctrl+Shift+R` check focused row, `Ctrl+N` add a link, `Ctrl+O` open a list file, `Ctrl+V` import clipboard links, `Ctrl+Enter` submit the Add Link dialog, `Ctrl+Shift+P` copy file page URL, `Ctrl+Shift+L` copy RAW URL, `Space` toggle focused-row selection, and `Shift+F10` open the context menu. `Esc` and `Alt+F4` run the app's close/Tray behavior.
- Opening the application with a saved non-empty list does not automatically start subscription checks. Checks begin only after a manual command or an enabled schedule reaches its trigger time.
- Detect Base64 only when the payload decodes as UTF-8 and contains recognizable proxy URI schemes (for example `vmess://`, `vless://`, `trojan://`, or `ss://`). Otherwise the format is Normal.
- Read the latest commit timestamp affecting the exact file path, not the repository's overall update time. RAW `Last-Modified` is a fallback when GitHub's commit API cannot supply the timestamp.
- Use conditional HTTP requests (ETag / If-Modified-Since) and cached line count/format. File reads use up to 20 workers; GitHub REST API requests for commit timestamps are serialized, spaced, and paused according to rate-limit headers.
- With alternate CDNs enabled, temporary GitHub RAW failures trigger repository fallback via jsDelivr, GitHack and Statically. The last successful mirror is tried first among alternatives. Gists use GitHack and Statically.
- CDN fallback serves RAW content and therefore can preserve line count, format, and file size when GitHub RAW is unavailable. It does not replace GitHub REST API requests for exact commit timestamps and does not increase the REST API quota.
- The first check still has to read the RAW body to count its lines and identify its format; the app does not download the full body again when GitHub confirms it is unchanged.
- Force-stop active file checks. Queued work is cancelled; in-flight requests finish at their own network timeout.
- A TimeServerTester-style Internet diagnostics window with 36 configured endpoints, endpoint-specific status/content checks, HTTP status, elapsed time, stop/retest controls, sorting, and independent-provider summary. The status-bar Internet label opens this page.
- Numeric settings use selectable ComboBoxes rather than step-by-step spin controls. Main and Internet Test window percentages are independent (50–100%), centered in the monitor work area, and 100% maximizes the window.
- Configurable internet-check concurrency (1–20) and Internet Test window size (50–100%).
- Scheduling modes: every N minutes, once, daily, weekly, and monthly. Persian date input is Jalali; English date input is Gregorian. Scheduling runs only while the app remains open, including in the System Tray; it does not install a separate Windows background task.
- Optional GitHub Releases update checking (off by default) at startup and at a user-configurable interval (1–10,080 minutes; default 360 minutes) while the app is running. When a stable release has the exact versioned EXE and SHA-256 metadata, the frozen Windows build can download, verify and replace itself with rollback support. Source runs open the release page instead. A real update cannot be verified until the public project repository and a release exist.
- Persian RTL and English LTR. On Windows, Persian locale defaults to Persian; any other locale defaults to English. A manual language choice is saved.
- Jalali Solar Hijri dates and Persian digits in Persian mode; Gregorian dates in English mode.
- Light, dark, and system themes; 1-pixel light-gray cell borders in both tables; optional gridline visibility; a directional progress bar. Owner, Repository, and File name remain LTR/left-aligned; date and age are centered with locale-aware text direction; file size is centered and RTL; Description is RTL/right-aligned in Persian and LTR/left-aligned in English.
- About Me, Update, Settings, Scheduling and Internet Test dialogs use the selected RTL/LTR direction, open centered in the monitor work area, and are activated/focused. The application name is localized in About Me and update-offer windows.
- In Persian mode, Scheduling is laid out RTL, including right-to-left radio ordering; the Scheduling and automatic-update checkbox indicators sit on the right edge.
- System Tray support and single-instance protection. Every restore from the System Tray reapplies the current configured main-window percentage and centers the window in the monitor work area.
- Export to PNG, JPG, TXT, CSV, JSON, JSONL, XML, YAML, TOML, HTML, PDF, DOCX, and XLSX.

## Quick start

1. Extract the package to a folder.
2. Install stable Python 3.15 or newer to run the source.
3. Run `run_windows.bat` for source execution, or `build_windows.bat` to build a standalone EXE.
4. Use **File** to enter links manually, paste from the clipboard or open a TXT document.
5. Click **Check all** for a manual inspection. **Force stop** appears while a check is active.

## Data and settings files

- `subscriptions.txt`: the active document; one canonical GitHub/Gist RAW URL per line. All changes to the list are written directly to this file.
- `subscriptions_state.json`: commit timestamp, RAW Last-Modified fallback, ETag, line count, exact file size in bytes, detected format, and inspection/error details for each link.
- `settings.json`: language, theme, gridlines, schedule, update interval, window size, request limits, and concurrency settings.
- `internet_check_urls.json`: the 36 endpoint definitions used by the Internet diagnostics page.
- `error_log.txt`: application error log.

These files are created beside the source or executable. User subscription data is not bundled into the source archive.

## Timestamp, line count and format semantics

The **Last updated** timestamp is derived from the latest GitHub commit affecting that file path. It is not the repository's overall last update. A RAW `Last-Modified` timestamp is displayed as a fallback if exact commit metadata cannot be retrieved. **Time since update** is calculated from that timestamp.

The line count and exact file size in bytes are calculated from the actual RAW content. Consequently, the first check needs to download the payload at least once. Both values are cached; an older cache record without file size is downloaded once to backfill that exact value. For large lists the app uses up to 20 concurrent workers, conditional requests and a local inspection cache; after the initial download, unchanged files generally need only small metadata responses. GitHub's unauthenticated API rate limits and the user's network speed mean a sub-10-second completion time cannot be guaranteed for every list.

A RAW payload is labelled **Base64** only when it decodes to UTF-8 text with recognizable proxy URI schemes. Otherwise it is labelled **Normal**. This is intentionally more conservative than treating every one-line file as Base64. A one-line Base64 subscription has a RAW line count of 1.

For multi-file Gists, provide the URL of the intended file. If a Gist page contains multiple files and the target cannot be inferred, the application refuses to choose a file arbitrarily.

## Internet diagnostics

The Internet Test page uses 36 configured endpoints from the same reference set as TimeServerTester. It is a standard independent resizable window with the native Windows Minimize, Maximize/Restore, and Close controls. A valid HTTP response (including 403, 404, or 429) is recorded as **HTTP reached**, but it is not automatically considered a successful content check. Each endpoint validates its expected status and, where configured, response body, JSON field, or public IP. IPv6-only endpoints are excluded from failure counts if IPv6 is unavailable. The overall network-reachable result requires at least two independent provider groups to respond; the stronger expected-check result is tracked separately.

## Scheduling and stop behavior

Scheduling supports Interval, Once, Daily, Weekly and Monthly modes. On Windows, Save and Apply registers a native Task Scheduler task for the logged-in user. Re-save existing schedules after upgrading. The app opens if closed; if already running, it receives a check request. Disable scheduling to remove the task.

Force stop cancels tasks that have not started and stops processing new inspection results. A network request already in progress may remain in its worker until its network timeout expires; the UI does not wait for it.

## GitHub API limitations

Per-file commit timestamps are read through GitHub's public REST API. GitHub documents a primary unauthenticated limit of 60 requests per hour per source IP. Therefore 40–50 links is not a fixed threshold: other applications or users behind the same public IP, or secondary rate limits, can trigger a limit earlier. The app serializes metadata API calls, inserts a short gap, reads rate-limit headers, and pauses until `Retry-After` or `x-ratelimit-reset` when GitHub reports that the quota is exhausted.

On success, Description shows only the RAW provider. Date lookup errors stay in the state file and do not increment failed downloads. Unknown dates are shown as a dash. Persian context menus use native Windows RTL layout. Mirrors can serve cached files. Disable CDN fallback to keep file paths off third-party mirrors.

## Application updates

When automatic updates are enabled, the app checks stable published GitHub Releases at startup and then at the selected interval while the application process is running. It does not install a hidden service or task that waits after the app exits. To enable live checks and installation, create the public `MojtabaFaal/GitHubSubscriptionMonitor` repository and publish releases with the exact asset name `GitHubSubscriptionMonitor_1.0.exe` (or the matching current APP_VERSION) and a SHA-256 sidecar. Automatic replacement is performed only by a frozen Windows executable after checksum validation; source mode opens the release page.

## Build the Windows executable

On Windows 10/11, install stable Python 3.15 or newer and run `build_windows.bat` from a **normal, non-elevated Command Prompt or Windows Terminal**. Do not use “Run as administrator”: PyInstaller warns against elevated builds. The script installs dependencies, runs all `test_*.py` tests, builds the app with `GitHubSubscriptionMonitor.spec`, and creates the versioned executable in `dist`:

`GitHubSubscriptionMonitor_1.0.exe`

The version is read through a temporary text file (not CMD `FOR /F` command substitution) to avoid the Windows command-parsing error encountered in the earlier build log. The spec bundles `internet_check_urls.json` together with the app.

A Windows EXE is not built in the Linux environment; create the final Windows binary on Windows using the supplied script.

## License

This project uses a custom non-commercial license that prohibits distributing modified versions without prior written permission. It is not an OSI-approved Open Source License. Third-party components remain subject to their own licenses. See `LICENSE`, `LICENSE_FA.txt`, and `THIRD_PARTY_NOTICES.txt`.

## Large lists

Concurrency limits RAW downloads. The progress bar counts completed RAW checks. Commit dates are processed separately while the app remains open. The status bar indicates pending dates. Starting a new run or pressing Force stop cancels outstanding date jobs. Missing dates can be retried on a later check. Background results are batched for display and persistence. Manual edits still save immediately.

Each RAW provider receives the full configured socket timeout. Slow routes can increase overall elapsed time. Stop skips further mirrors after the current request finishes. Commit requests retain a six-second maximum socket timeout.

Check all clears the displayed date, age, lines, file size and description while each row waits for a fresh response. Results are sorted by age, newest first. Undated rows follow dated rows.

### File timestamp fallback
If REST does not return a valid timestamp, repository files are checked using the exact-file web latest-commit endpoint and then structured data from the exact-file history page. These are undocumented web interfaces and may change or be blocked. Repository-wide timestamps and CDN headers are not used as commit dates. Existing direct RAW Last-Modified fallback behavior is retained. Successful content source remains the primary description.
