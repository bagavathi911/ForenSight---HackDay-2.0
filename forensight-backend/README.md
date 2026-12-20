# ForenSight AI – Backend

Flask + SQLite REST API that finds exact duplicates (SHA-256) across supported files and
visually similar images (pHash + dHash, Hamming distance).
**Similarity results are preliminary indicators, not proof of origin, authenticity or tampering.**

## Quick start
```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env                                  # Windows: copy .env.example .env
python app.py                                         # http://localhost:5000
pytest -v                                             # run the tests (113)
```
Production-style: `gunicorn app:app --bind 0.0.0.0:5000 --workers 1 --threads 4`
(keep 1 worker for SQLite simplicity). Python 3.11.

## Render deployment

The included `render.yaml` creates a Python web service with a persistent 1 GB disk. The
database and uploaded evidence are stored on `/var/data`, so they survive application
redeploys. Render will prompt for `ADMIN_PASSWORD_HASH` when the Blueprint is created.

1. Push this `forensight-backend` directory to a Git repository.
2. In Render, create a **Blueprint** from the repository and select `render.yaml`.
3. Set `ADMIN_PASSWORD_HASH` to a Werkzeug password hash:
   `python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('your-password'))"`
4. Deploy. The health check is `/api/health`.

For a manual web-service deployment, use:

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`
- Environment: `DATABASE_PATH=/var/data/forensight.db`,
  `EVIDENCE_DIR=/var/data/evidence`, `DEBUG=false`, `ADMIN_PASSWORD_HASH=<generated hash>`
- Persistent disk: mount `/var/data`, at least 1 GB

Do not use the demo `admin` password in production. The Blueprint uses Render's paid `starter`
plan so the persistent disk is available. For a free web service, omit the disk and expect
data loss during restarts.

## Frontend
A no-build single-page UI lives in `frontend/index.html` and is served by Flask at **http://localhost:5000/** (same origin as the API, so no CORS setup). Dashboard, evidence gallery + detail, clusters, similarity table, drag-and-drop upload and report export. To host it elsewhere, set `window.FORENSIGHT_API = "https://your-backend"` before the script.

## Supported files

Images: JPG, JPEG, PNG, WEBP, BMP, TIFF, GIF.

Videos: MP4, AVI, MOV, MKV.

Documents: PDF, DOCX, DOC, TXT.

Audio: MP3, WAV, AAC, FLAC.

Archives: ZIP, RAR, 7Z.

Spreadsheets: XLSX, XLS, CSV.

The actual processing and comparison capabilities are:

| Category | Exact duplicate | Near duplicate | Current limitation |
|---|---|---|---|
| Images | SHA-256 | pHash/dHash | Valid image content required; GIF animation frames are not separately compared |
| Videos | SHA-256 | Representative FFmpeg-decoded frame pHashes | Codec support depends on bundled FFmpeg; audio tracks are ignored |
| Documents | SHA-256 | Normalized extracted text | PDF scanned-image text is not extracted; DOC uses a printable-run fallback |
| Audio | SHA-256 | FFmpeg-decoded spectral fingerprint | Audio shorter than 2048 decoded samples is rejected; codec support depends on FFmpeg |
| Archives | SHA-256 | ZIP/7Z entry names + contents; RAR entry names + CRC metadata | RAR contents are not extracted or compared |
| Spreadsheets | SHA-256 | Normalized cell values | XLSX formulas use cached values; XLS/XLSX formatting is ignored |

The 25 format names are accepted and validated by extension. Generic formats are processed
by category-specific fingerprints, then compared with Hamming distance. Exact bytes are always
identified by SHA-256. Generic category scores are heuristics, not proof of origin or content
equivalence.

## Case and folder management

The file manager supports multiple cases, nested folders, uploads into a selected folder,
search, breadcrumbs, file/folder previews, downloads, rename, move, and delete.

Case/folder APIs:

| Method | Path | Protection |
|---|---|---|
| GET | `/api/cases` | none |
| POST | `/api/cases` | none |
| GET | `/api/cases/{case_id}/tree` | none |
| GET | `/api/cases/{case_id}/contents?folder_id=&q=` | none |
| POST | `/api/cases/{case_id}/upload` | none |
| POST | `/api/cases/{case_id}/folders` | none |
| PATCH | `/api/cases/{case_id}` | administrator password |
| PATCH | `/api/cases/{case_id}/folders/{folder_id}` | administrator password |
| PATCH | `/api/cases/{case_id}/files/{evidence_id}` | administrator password |
| POST | `/api/cases/{case_id}/folders/{folder_id}/move` | administrator password |
| POST | `/api/cases/{case_id}/files/{evidence_id}/move` | administrator password |
| POST | `/api/cases/{case_id}/bulk` | administrator password |
| DELETE | `/api/cases/{case_id}/files/{evidence_id}` | administrator password |
| DELETE | `/api/cases/{case_id}/folders/{folder_id}` | administrator password |
| DELETE | `/api/cases/{case_id}` | administrator password |

Protected requests must include `password` in the JSON body. The password is checked against
`ADMIN_PASSWORD_HASH` on every request. No frontend token or persistent authorization is created.
The default demo password is `admin`; set `ADMIN_PASSWORD_HASH` to a generated Werkzeug hash
before production use:

```bash
python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('your-password'))"
```

Moving files updates only their folder placement. Evidence IDs, SHA-256, perceptual fingerprints,
comparison rows, metadata, and cluster membership remain unchanged. Moving folders updates only
the folder hierarchy and never deletes evidence. Folder/case delete endpoints report an impact
count and cascade delete affected evidence and subfolders.

## Chain of custody

Each case has a **Chain of Custody** tab with a chronological timeline. The audit API is
password-protected and supports evidence, action-type and date filters:

| Method | Path | Protection |
|---|---|---|
| GET | `/api/cases/{case_id}/custody?evidence_id=&action_type=&date_from=&date_to=` | administrator password |

Protected reads use `X-Admin-Password` or `password` in a JSON body. The API records upload,
view, download, rename, move, delete, duplicate detection/comparison and report-generation
activities. Every entry contains an activity ID, case/evidence IDs when applicable, action,
original/new values, user identity, UTC timestamp, details, and hash-chain fields.

Custody rows are append-only at the database layer through SQLite triggers. Normal application
users have no update/delete API. Evidence and custody writes are committed together in the same
SQLite transaction, so a failed evidence operation rolls back its audit entry.

The chain uses SHA-256 links (`previous_hash`/`entry_hash`) to make accidental or direct
modification detectable by the integrity verifier. **Hash chaining alone does not make storage
tamper-proof.** A person with database administrator access can rewrite rows and recompute
hashes, or alter/disable the triggers. For forensic assurance, protect database backups and
write-protected storage, restrict database privileges, and independently verify the chain.

PDF investigation reports include the chain of custody and its integrity status. JSON reports
also include custody records; CSV remains evidence/comparison focused.

**RAR is partially supported:** valid RAR files are uploaded and exact duplicates are detected,
but near-duplicate comparison uses only entry names and CRC metadata. RAR member contents are
not extracted.

**Legacy DOC is partially supported:** the current fallback extracts printable ASCII/UTF-16
runs from the OLE container. It does not implement full Word binary parsing, so complex or
encrypted DOC files may produce an incomplete fingerprint.

## How detection works
| Result | Rule |
|---|---|
| **Exact Duplicate** | SHA-256 identical (bytes identical; filename/extension irrelevant) |
| **Near Duplicate** | SHA-256 differs, mean distance <= image threshold (default 5) or generic threshold (default 12) |
| **Potential Match** | mean distance <= image threshold (default 10) or generic threshold (default 20) |
| **No Match** | anything larger |

Images are EXIF-oriented, flattened onto white if transparent, converted to grayscale and
resized to 256x256 (OpenCV) before hashing (64-bit hashes). `similarity_score = 100 x (1 - mean distance / 64)`.
It is a heuristic, **not a probability**.

Generic formats use the same 64-bit fingerprint and score shape. Their near/potential thresholds
are raised to 12/20 because the category fingerprints are intentionally less precise than image
perceptual hashes.

**Clusters**: files linked by Exact/Near relationships (single-linkage, union-find). Only groups of 2+
files are clusters; unrelated files stay out. Cluster IDs are deterministic and stay stable as a cluster grows.

**Dashboard counts** (each file has exactly one status, judged against *earlier* uploads, so
`total = unique + exact + near`): `exact_duplicate` = same SHA-256 as an earlier file;
`near_duplicate` = not exact but Near Duplicate of an earlier file; `unique` = everything else
(first-seen originals and unrelated files).

Every new upload is compared to all existing files (one row per pair in `comparisons`, ordered so
`evidence_id_1 < evidence_id_2`), which is fine for hackathon-scale data (hundreds to a few thousand files).

## Response format
```json
{ "success": true,  "message": "OK", "data": { } }
{ "success": false, "error": { "code": "EVIDENCE_NOT_FOUND", "message": "...", "details": null } }
```

## Endpoints
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | health + DB check |
| POST | `/api/evidence/upload` | multipart, field `files` (repeatable). 201 if >=1 accepted (with `rejected` list), 400 no files / too many, 422 all rejected, 413 request too large |
| GET | `/api/evidence` | `?status=unique\|exact_duplicate\|near_duplicate&q=name&limit=50&offset=0` |
| GET | `/api/evidence/{id}` | details + related evidence |
| DELETE | `/api/evidence/{id}` | permanently delete one evidence file and its comparisons |
| GET | `/api/evidence/{id}/image` | image bytes by ID (never by path) |
| GET | `/api/dashboard/stats` | counts, thresholds, definitions, `recent_uploads` (`?recent=5`) |
| GET | `/api/duplicates` | exact groups + near-duplicate pairs |
| GET | `/api/similarities` | `?classification=&min_score=&evidence_id=&include_no_match=true&limit=&offset=` (No Match hidden by default) |
| GET | `/api/compare` | `?evidence_id_1=&evidence_id_2=` live comparison (extra) |
| GET | `/api/clusters` | all clusters |
| GET | `/api/clusters/{id}` | members + pairwise relationships |
| POST | `/api/clusters/rebuild` | re-apply current thresholds + rebuild clusters (extra) |
| GET | `/api/reports/export` | JSON report; `?include_no_match=true`, `?download=true` |
| GET | `/api/reports/export?format=pdf&download=true` | PDF investigation report |
| GET | `/api/reports/export?format=csv&download=true` | CSV evidence/comparison report |
| GET | `/api/cases/{case_id}/custody` | protected chronological chain, filters and integrity |

Error codes include: `NO_FILES`, `TOO_MANY_FILES`, `NO_VALID_FILES`, `INVALID_ID`, `INVALID_PARAMETER`,
`EVIDENCE_NOT_FOUND`, `CLUSTER_NOT_FOUND`, `PAYLOAD_TOO_LARGE`; per-file rejection codes: `EMPTY_FILE`,
`FILE_TOO_LARGE`, `UNSUPPORTED_EXTENSION`, `INVALID_IMAGE`, `CORRUPTED_IMAGE`, `IMAGE_TOO_LARGE`, `IMAGE_TOO_SMALL`.

### Examples
```bash
curl -F files=@a.png -F files=@copy.png -F files=@small.jpg http://localhost:5000/api/evidence/upload
```
```json
{ "success": true, "message": "3 file(s) uploaded.", "data": {
  "summary": { "received": 3, "accepted": 3, "rejected": 0 },
  "rejected": [],
  "uploaded": [ {
    "id": "31462fda-ab69-4c2d-aaba-1526df1a5158", "original_filename": "small.jpg",
    "file_format": "JPEG", "file_size": 2303, "width": 128, "height": 128,
    "uploaded_at": "2026-12-19T05:53:18.254033+00:00",
    "sha256": "98c6d71f...", "phash": "949e72d13d2969e1", "dhash": "346c6376f4dcdcec",
    "image_url": "/api/evidence/31462fda-.../image",
    "duplicate_status": "near_duplicate", "duplicate_status_label": "Near Duplicate",
    "duplicate_of": "ca3c85e3-...", "cluster_id": "391026b8-...",
    "related_evidence_ids": ["ca3c85e3-..."],
    "related_evidence": [ { "evidence_id": "ca3c85e3-...", "original_filename": "a.png",
      "classification": "Near Duplicate", "sha256_match": false,
      "phash_distance": 0, "dhash_distance": 0, "similarity_score": 100.0 } ]
  } ] } }
```
```bash
curl http://localhost:5000/api/similarities?limit=1
```
```json
{ "success": true, "message": "OK", "data": { "total": 3, "limit": 1, "offset": 0,
  "items": [ { "evidence_id_1": "ca3c85e3-...", "evidence_id_2": "dcbef7c8-...",
    "filename_1": "a.png", "filename_2": "copy.png", "sha256_match": true,
    "phash_distance": 0, "dhash_distance": 0, "similarity_score": 100.0,
    "classification": "Exact Duplicate", "created_at": "2026-12-19T05:53:18.250325+00:00" } ],
  "note": "similarity_score is a heuristic ... not a probability" } }
```
```bash
curl http://localhost:5000/api/dashboard/stats
```
```json
{ "success": true, "data": { "total_evidence": 4, "unique_evidence_count": 2,
  "exact_duplicate_count": 1, "near_duplicate_count": 1, "exact_duplicate_group_count": 1,
  "similarity_group_count": 1, "potential_match_pair_count": 0,
  "recent_uploads": [ "..." ], "thresholds": { "...": "..." }, "definitions": { "...": "..." } } }
```
Cluster list item: `{ "id", "cluster_name", "size", "cluster_type": "exact_duplicates|near_duplicates", "distinct_sha256_count", "member_ids", "members": [{evidence_id, original_filename}], "created_at" }`.

Report (`/api/reports/export`) `data`: `report_id`, `generated_at`, `disclaimer`, `limitations`, `thresholds`,
`summary`, `exact_duplicate_groups`, `near_duplicate_groups`, `similarity_comparisons {total, items}`, `evidence_metadata`.

The UI offers JSON, PDF, and CSV exports. PDF and CSV exports reuse the same report builder and
contain only actual evidence/comparison findings. PDF includes a cover page, case details,
summary, evidence metadata, exact/near/potential findings, methodology, limitations, disclaimer,
and page numbers. CSV includes evidence IDs, filenames, formats, sizes, SHA-256 hashes, statuses,
timestamps, case/folder IDs, and applicable comparison fields.

## Lovable (React) integration
1. Run the backend; expose it publicly for the demo (e.g. `ngrok http 5000` or `cloudflared tunnel --url http://localhost:5000`).
2. In Lovable, set `VITE_API_URL` to that base URL (e.g. `https://xxxx.ngrok-free.app`).
3. Upload:
```ts
const form = new FormData();
for (const f of files) form.append("files", f);            // do NOT set Content-Type manually
const res = await fetch(`${API}/api/evidence/upload`, { method: "POST", body: form });
const { success, data, error } = await res.json();
```
4. Show images with `<img src={`${API}${item.image_url}`} />`.
5. CORS: `CORS_ORIGINS=*` works for the demo; to restrict use
   `CORS_ORIGINS=https://.*\.lovable\.app,https://.*\.lovableproject\.com,http://localhost:5173`.
   (ngrok free tier may show an interstitial page; add header `ngrok-skip-browser-warning: 1` on requests.)

## Project layout
- `app.py` app factory, CORS, error handlers; `config.py` env settings
- `routes/` thin HTTP layer; `services/` logic: `image_processor` (validation/normalisation),
  `hash_service` (SHA-256, pHash, dHash, Hamming), `comparison_service` (classification, statuses),
  `clustering_service`, `evidence_service` (upload pipeline), `stats_service`, `report_service`
- `database/` schema + connection/transaction helper; `utils/` responses, errors, validators
- `storage/evidence/` uploaded files (generated UUID filenames; originals are metadata only)

## Security notes
Content-based validation (Pillow), size/dimension/pixel limits, sanitised original filenames never used
as paths, UUID stored names written with exclusive-create (no overwrite), images served only by ID via
`send_from_directory`, no filesystem paths in responses, JSON-only errors with no stack traces,
per-file DB transactions with file cleanup on failure.

Case/folder protected operations require a fresh administrator password on every request.
Password hashes are configured through `ADMIN_PASSWORD_HASH`; plain passwords are never returned
by the API or stored in frontend code.

## Known limitations

- RAR content extraction is not implemented; near matching is metadata-only.
- Legacy DOC uses printable-run extraction, not full Word binary parsing.
- PDF text extraction does not OCR scanned pages.
- Video and audio decoding depends on the bundled FFmpeg executable and supported codecs.
- GIF near matching compares normalized frames only as a still image, not animation timing.
- Archive comparison is not a malware scanner and does not execute archive contents.
- XLSX formula results use cached values; formatting and formulas are not compared.
Cropping, rotation, overlays and heavy edits can defeat detection; perceptual hashes can collide on
visually similar but unrelated images; no authentication (add before any real use); SQLite and
all-pairs comparison are sized for demo-scale data.
