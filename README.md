# Research Image Annotator

Offline Windows desktop app for reviewing local image collections. Python 3.11+,
PySide6 / Qt (pinned to 6.8.3), SQLite, and the Python standard library. No network access at runtime,
analytics, image modification, or image bytes stored in sessions.

## Install and run

Install standard CPython 3.12 for Windows with the Python launcher, then double-click
`install.bat` once (internet required to install Qt). Double-click `launch.bat` to run.
The installer creates a local `.venv` folder. Prefer standard CPython over Anaconda
to avoid conflicting Qt DLLs.

For another Python 3.11+ installation, from PowerShell in this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m annotator
```

Choose **File → New session**. Open `example-project.json` (demonstrates all five
input types), or use **Create / edit project**. Choose any accessible local image
folder, reviewer ID, natural or randomized order, and an unused SQLite filename.
Bring your own images. The example project contains only annotation settings.
Each reviewer creates a separate session and can reuse the same project and images.

Keep image folders, custom project files, sessions and CSV exports outside the
repository. Session files contain reviewer IDs, image paths and responses.
Custom project files can include a default reviewer ID and output directory.

Use **File → Resume session** to continue. The saved image and field are restored;
folder inventory changes produce a warning. Missing images keep their original
identities and annotations. New files are ignored. **Project → Relink image folder**
accepts a moved folder only if it contains all frozen relative paths. To include new
files or change an annotation schema, start a new session.

## Annotation controls

| Input | Action |
| --- | --- |
| 1–9, 0 | Choose/toggle category using the top row or number pad with Num Lock enabled (0 is the tenth category) |
| Enter | Confirm multi-select, slider, number, or text; continue |
| Tab / Shift+Tab | Skip to next / previous field without committing a draft |
| Left / Right | Previous / next image, outside text and numeric editors |
| Up / Down | Slider: one scale step up / down |
| N | Notes, outside text and numeric editors |
| Ctrl+Enter / Escape in Notes | Save and close / discard and close |
| Backspace | Clear committed response outside text/numeric editors |
| Ctrl+Z | Undo latest committed response/clear outside editors; native undo inside editors |
| Ctrl+N / Ctrl+O / Ctrl+E | New / resume session / export CSV |
| Ctrl+, | Project settings |
| Wheel over image / drag | Zoom / pan |
| Double-click image | Reset to fit |

All annotation, field/image navigation, notes, clear and undo actions also have mouse
controls. Only the active field's options are displayed. Focus returns to that
field's first response control or editor after navigation and commit. Image
navigation chooses the first incomplete required field; if none, the first field.
Forward Tab from the final field goes to the next image's first incomplete required
field; reverse Tab across an image boundary goes to the preceding image's last field.
At the collection boundaries, navigation stays at the first/last field.

Settings provide field add/remove/reorder, category lists, scale settings, numeric
bounds, display preferences, bindings, default reviewer/output directory and CSV
filename convention. Category shortcuts can be set per field, separated by commas;
additional categories can use letters or modified keys. Unassigned categories remain
clickable. Required navigation and application shortcuts are reserved. Global
bindings must be distinct from category keys. Printable annotation shortcuts never
intercept text or numeric editing. The Notes button is always available.

## Saving, drafts, and completion

Single-select choices and rating **buttons** commit immediately. Multi-select,
slider, numeric and text controls commit only on Enter or Confirm. Sliders start
missing: a visible thumb at the minimum does not constitute a response. Adjust the
slider (or press Down at its minimum) before confirming. Turning off immediate
auto-advance leaves category/rating button commits on the same field. Turning off
image auto-advance leaves final-field commits on the current image. Manual Tab
always remains available.

Confirmed empty multi-select `[]` is a valid completed response even for a required
field. Blank/whitespace-only text and blank numeric submissions mean **missing**,
for optional and required fields alike; a required blank stays active. Numeric
responses preserve submitted spelling after outer whitespace is removed, including
decimal places and exponent notation. Numbers must be finite; integer-only fields
accept mathematically integral values. Text preserves nonblank whitespace/content.

Drafts survive field/image navigation during the current run but are not persisted
or exported. The field status marks them as unsaved. Closing the app discards drafts.
Committed edits, clearing, notes and navigation are saved incrementally and
transactionally. Annotation writes run on a dedicated worker, and the UI confirms
success and advances only after durable commit. Closing waits for pending writes.
Undo history covers committed responses and clears during the current run, and
does not include notes or survive restarting.

SQLite uses WAL journaling; keep the `.sqlite`, `-wal` and `-shm` files together
while the app is open. Close the app before copying or backing up a session.
Each open session should have a single writer app. Session files are never replaced
by the New workflow. Their exact locations are chosen by the reviewer and shown
in the window title.

The field IDs, types, options, scales, required flags and order are locked once a
response or note is committed, including clearing. Display and global keyboard
preferences remain editable. Export/import a reusable JSON via Project settings.
Project JSON contains no reviewer responses and is separate from a SQLite session.

**Review incomplete** lists specific required missing fields and jumps directly to
one. Export reports complete/incomplete image counts and allows explicit incomplete
export unless disabled in settings. A required multi-select with zero confirmed
options counts as complete. Optional fields do not affect completion.

## File formats

`example-project.json` documents the complete project structure. Fields have a
unique ASCII ID beginning with a letter, a visible label, `required` Boolean, and
one of `single`, `multi`, `rating`, `numeric`, `text`. Categories use an ordered
`options` list and optional `shortcuts` list. Rating uses `min`, `max`, `interval`
and `style` (`slider` or `buttons`); decimal strings avoid binary rounding concerns.
Numeric uses optional `min` / `max` and `integer`. Text has no type settings.

Ratings require finite endpoints, positive interval, max ≥ min, and an interval
that reaches max within 1e-9 steps; at most 10,001 positions are accepted to keep
controls manageable. Min = max is a valid one-position scale.

Images: JPG/JPEG, PNG, WebP, BMP and TIFF; optional recursive inclusion. Qt decides
decoder availability. Unreadable/corrupt images show a placeholder without dropping
their records. TIFF uses the first frame. Images reset to fit on navigation by
default; disabling fit shows new images at native pixel scale. Reset to fit and
double-click remain available.
Only the current image is decoded; all ~1,000 images are never loaded at once.
Natural relative-path ordering puts `image_2` before `image_10`. Random order is
generated once; both the seed and actual order are persisted. Image UUIDs and
relative paths prevent duplicate basenames in different subfolders from colliding.

CSV is UTF-8 with BOM for Windows spreadsheet compatibility, with one row per
indexed image in frozen presentation order. Column order:

1. `reviewer_id`, `filename`, `relative_path`, `image_id`, `presentation_index` (one-based).
2. Each field in project order. Single/rating/numeric/text: field ID as the column.
   Multi-select: `<id>__completed`, then `<id>__<safe_option>` per category in order.
3. `notes` (independent, multiline CSV-quoted image notes).

Missing values are blank. Confirmed multi-selects use completed `1` and category
`1`/`0`; an untouched field has all its cells blank. CSV header collisions are
rejected. Option suffixes and filename IDs replace punctuation/whitespace with
underscores, retaining ASCII letters/digits/underscores. Original reviewer IDs and
image filenames remain intact in rows. The default output filename is
`{project}_{reviewer}_annotations.csv`; both placeholders are required. The native
save dialog confirms CSV/JSON replacement. Existing sessions cannot be overwritten.

## Tests and structure

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Tests generate their own images in temporary folders.
Qt tests run with the offscreen platform, exercise actual widgets and key events,
and require the installed dependency. Pure logic tests use only the standard
library. Modules: `config.py` validates projects/responses; `indexing.py` discovers
and orders images; `session.py` handles SQLite; `export.py` writes CSV; `settings.py`
and `ui.py` implement Qt settings/workflow. No web server or external service runs.
