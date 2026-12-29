# USD Asset Management API (`usd-ams-api`)

A RESTful Asset Management System (AMS) built with **FastAPI**, **OpenUSD (`pxr`)**, **SQLAlchemy (async PostgreSQL)**, **SeaweedFS (S3-compatible object storage)**, and **Celery + Redis** for animation and VFX production pipelines.

## Key Features

- **Non-Destructive Versioning:** Immutable department versions (`v001`, `v002`, ...) serialized via pessimistic PostgreSQL row locks (`FOR UPDATE`), SHA-256 checksums, and S3 rollback compensation.
- **OpenUSD Semantic & Pipeline Sanity Checks:** Validates uploaded `.usd`, `.usda`, and `.usdc` layers using `UsdValidation`, enforcing `defaultPrim`, studio `upAxis` / `metersPerUnit`, and portable relative asset paths across sublayers, references, payloads, and shader/texture asset attributes.
- **DCC Metadata Preservation:** Merges `version` and `author` tracking tags into `customLayerData` and `comment` without overwriting existing DCC metadata.
- **Dailies Review Workflow & Immutable History:** Appends review transitions (`Pending` → `In progress` → `Approved` / `Rejected`) while preserving full review feedback history per version.
- **Automated OpenUSD Component Assembly:** On version approval, a Celery worker builds an immutable versioned master assembly (`{asset}_master_vXXX.usda`) using `Kind="component"`, `Usd.ModelAPI` `assetInfo`, `Payload` for base `model` geometry (enabling `LoadNone` in layout), and LIVRPS-ordered `References` for downstream departments (`anim`, `cfx`, `rig`, `lookdev`).
- **Headless Turntable GIF Previews:** After assembling each master, the worker renders a 360-degree studio-lit turntable `.gif` via headless Blender (`--background`) and stores it immutably alongside the master in S3 (`{asset}_master_vXXX_preview.gif`).
- **External Dependencies & Asset Resolution:** Supports textures/UDIMs/sub-layers linked per version, self-contained `.usdz` packaging (`/resolve`), and pre-signed URL + SHA-256 manifests (`/resolve/manifest`) for DCCs and custom `ArResolver` plugins.
- **Dependency Graph Analysis & Impact Tracking:** Analyzes USD stages with `UsdUtils.ComputeAllDependencies` and `Sdf.Layer` arc inspection to return a normalized tree, flat edge list, broken-path diagnostics (`unresolved_usd_path`, `missing_in_storage`, `non_portable_path`), cycle detection, and $O(V + E)$ diamond-DAG deduplication (`is_shared`). An indexed `asset_dependency_edges` table (`is_resolved` boolean + composite `(target_asset_id, source_asset_id)` index) powers fast blast-radius queries via a cycle-safe PostgreSQL recursive CTE.
- **USD Version Diff & Side-by-Side Comparison:** Compares two master assemblies or department versions (`?v1=1&v2=3`) to report aggregate and per-mesh vertex/polygon deltas (`UsdGeom.Mesh`, including instance proxies and time-sampled fallback), hierarchical prim-tree changes (`added`, `removed`, `type_changed`, and ancestor `modified` propagation), added/removed materials and direct `MaterialBindingAPI` changes, plus a labeled dailies side-by-side PNG cached idempotently in S3.

---

## Architecture Overview

```text
Client / DCC (Maya, Houdini, Unreal, usdview)
   │
   ├── REST API (FastAPI + uvicorn) ──▶ OpenUSD Validation & Metadata (pxr)
   │       │
   │       ├── PostgreSQL (SQLAlchemy Async + Alembic)
   │       ├── SeaweedFS S3 (Boto3 ObjectStorageClient)
   │       └── Redis Broker ──▶ Celery Worker (tasks.build_master + Redis Lock)
```

---

## Tech Stack

- **Python** >= 3.10
- **API:** FastAPI, Uvicorn, Pydantic v2
- **OpenUSD:** `usd-core >= 26.8` (`Usd`, `Sdf`, `UsdGeom`, `UsdShade`, `UsdUtils`, `UsdValidation`, `Kind`)
- **Database:** PostgreSQL + `sqlalchemy[asyncio]` + `asyncpg` + Alembic
- **Object Storage:** SeaweedFS (S3 API) via `boto3`
- **Image Processing:** Pillow (`pillow >= 10.0.0`) for turntable GIF encoding and side-by-side diff PNG compositing
- **Background Tasks:** Celery + Redis

### System Dependencies
- **Blender:** Headless 3D scene rendering
- **FFmpeg:** Frame sequence to GIF encoding

---

## Quick Start

### 1. Start Infrastructure Services

Launch PostgreSQL, SeaweedFS (S3 on port `9000`), and Redis (`6379`) using Docker Compose:

```bash
docker compose up -d
```

### 2. Configure Environment

Create a `.env` file based on `.env.example`:

```dotenv
# Database
DB_HOST=localhost
DB_PORT=5432
DB_USER=postgres
DB_PASSWORD=password
DB_NAME=ams
DB_URL=postgresql+asyncpg://postgres:password@localhost:5432/ams

# Object Storage (SeaweedFS S3)
OBJECT_STORAGE_ENDPOINT=http://localhost:9000
OBJECT_STORAGE_ACCESS_KEY=fsadmin
OBJECT_STORAGE_SECRET_KEY=fsadmin
OBJECT_STORAGE_SECURE=False
OBJECT_STORAGE_BUCKET_NAME=ams
PRESIGNED_URL_EXPIRY_SECONDS=3600

# Local Cache & Limits
CACHE_DIR=./.ams-cache
MAX_UPLOAD_BYTES=524288000

# Redis / Celery
REDIS_HOST=localhost:6379
WORKER_DB=0

# Pipeline & OpenUSD Standards
CORS_ORIGINS=http://localhost:3000
MASTER_DEPENDENCIES=model,rig
LAYER_STRENGTH_ORDER=anim,cfx,rig,lookdev,model
STUDIO_UP_AXIS=Y
STUDIO_METERS_PER_UNIT=1.0
STRICT_STAGE_METRICS=True

# Preview Rendering (Blender Headless Turntable GIF)
PREVIEW_ENABLED=True
PREVIEW_STRICT=False
BLENDER_EXECUTABLE=blender
BLENDER_RENDER_ENGINE=BLENDER_EEVEE_NEXT
BLENDER_TIMEOUT_SECONDS=180
PREVIEW_RESOLUTION_X=512
PREVIEW_RESOLUTION_Y=512
PREVIEW_TURNTABLE_FRAMES=24
PREVIEW_TURNTABLE_FPS=12
```

### 3. Install Dependencies & Apply Migrations

```bash
python -m venv env
# Linux/macOS: source env/bin/activate
# Windows PowerShell: .\env\Scripts\Activate.ps1

pip install -e ".[dev]"
alembic upgrade head
```

### 4. Run the API Server & Celery Worker

Start the FastAPI server:

```bash
python server.py
# Or with uvicorn directly:
uvicorn server:app --host 0.0.0.0 --port 8000
```

In a separate terminal, start the Celery worker:

```bash
celery -A src.worker.worker.worker_app worker --loglevel=info
```

Interactive OpenAPI documentation is available at `http://localhost:8000/docs`.

---

## API Endpoints (`/api/v1`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/assets` | List all registered assets. |
| `POST` | `/api/v1/assets` | Create a new asset (`name`, `asset_type`). Returns `409` on type conflict. |
| `GET` | `/api/v1/assets/types` | List distinct asset types. |
| `GET` | `/api/v1/assets/{asset_id}/departments` | List departments for an asset. |
| `GET` | `/api/v1/assets/{asset_id}/departments/{department_name}/versions` | List all versions, reviews, and dependencies for a department. |
| `POST` | `/api/v1/assets/{asset_id}/departments/{department_name}/publish` | Validate and publish a new USD version (with optional `dependencies` files). |
| `POST` | `/api/v1/assets/{asset_id}/departments/{department_name}/versions/{version_number}/dependencies` | Attach an external dependency (texture, UDIM, sub-layer) to an existing version. |
| `PUT` | `/api/v1/assets/{asset_id}/departments/{department_name}/versions/{version_number}/review` | Append a dailies review entry (`In progress`, `Approved`, `Rejected`). Approving triggers master assembly build. |
| `GET` | `/api/v1/assets/{asset_id}/resolve` | Download the latest approved master assembly packaged as a self-contained `.usdz` file. |
| `GET` | `/api/v1/assets/{asset_id}/resolve/manifest` | Return pre-signed S3 URLs and SHA-256 checksums for the master, layers, dependencies, and preview. |
| `GET` | `/api/v1/assets/{asset_id}/preview` | Download the latest master turntable `.gif` preview. |
| `GET` | `/api/v1/assets/{asset_id}/dependencies/graph` | Analyze the latest master (or a specific `department_name` + `version_number`) via `UsdUtils.ComputeAllDependencies`, returning linked files, broken paths, cycles, diamond-deduplicated tree (`include_tree`), and downstream impact. |
| `GET` | `/api/v1/assets/{asset_id}/impact` | Query the indexed reverse dependency graph for internal `affected_masters` and direct/transitive downstream `affected_assets` and `affected_scenes` (no S3 downloads required). |
| `GET` | `/api/v1/assets/{asset_id}/diff` | Compare two versions (`v1`, `v2`) of an asset's master assembly (or a specific `department_name`), returning vertex/polygon deltas, prim-tree changes, material/binding diffs, and metadata + pre-signed URL for the side-by-side comparison PNG. |
| `GET` | `/api/v1/assets/{asset_id}/diff/image` | Download the labeled side-by-side comparison PNG (`image/png`) for two versions (`v1`, `v2`), generating and caching it in S3 if absent. |

### Dependency Graph & Impact Analysis Notes

- **Forward graph (`/dependencies/graph`):** Stages files tolerantly so missing S3 objects are reported as `missing_in_storage` instead of failing with HTTP `404`. All internal temp paths are normalized to portable POSIX paths.
- **Query parameters:**
  - `department_name` & `version_number`: Optional pair to inspect a specific department version instead of the latest approved master assembly.
  - `include_tree` (default `true`): Set to `false` to skip nested tree serialization on very large stages while preserving `layers`, `assets`, `edges`, `broken_paths`, and `has_cycles`.
- **Diamond DAG & cycle safety:** Edges and broken paths are extracted once per unique layer ($O(V + E)$). Layers already expanded in another branch of a diamond DAG are emitted with `is_shared: true` to prevent exponential blowup, while true back-edges set `status: "cycle"` and `has_cycles: true`.
- **Reverse impact (`/impact`):** Cross-asset references (`../asset/...`, `../../asset/...`, `assets/...`, or `ams://assets/...`) and master component links are indexed into `asset_dependency_edges` during `publish_version` and `build_master_usd`. Downstream `affected_scenes` filter assets whose `asset_type` is in `{"set", "scene", "shot", "sequence", "environment"}`.

### Version Diff & Side-by-Side Comparison Notes

- **Query parameters:**
  - `v1` & `v2` (required, `>= 1`): Base and target version numbers to compare.
  - `department_name` (optional): Compare two versions of a specific department branch (e.g., `model`, `lookdev`) instead of `MasterAssembly` versions.
  - `include_tree` (default `true`): Set to `false` to skip the nested hierarchical `prim_tree.tree` while keeping flat `added`, `removed`, and `type_changed` summaries.
  - `include_image` (default `true`, `/diff` only): Set to `false` to skip side-by-side PNG generation/lookup and return only structured USD diff data.
- **Side-by-side image resolution order (`side_by_side_image.source`):**
  1. `cached`: Serves an existing immutable comparison PNG already stored in S3 (`assets/{asset}/diffs/...` or `assets/{asset}/{dept}/diffs/...`).
  2. `preview_frames`: Reuses frame `0` from each master's existing turntable `.gif` preview without invoking Blender.
  3. `rendered`: Falls back to `BlenderPreviewRenderer.render_still` (`--frames 1`) when a preview GIF is absent and rendering is enabled.
  4. `unavailable`: On `/diff`, returns `available: false` with an `unavailable_reason` without failing the structural diff; `/diff/image` returns HTTP `404`.
- **OpenUSD metrics:** Counts polygon faces via `faceVertexCounts` (no implicit quad triangulation), traverses `Usd.TraverseInstanceProxies()`, falls back to the earliest time sample for animated attributes without a `Default` value, and reports both `UsdShade.Material` additions/removals and direct `MaterialBindingAPI` changes.

---

## Sample Assets & Test Fixtures

### Portfolio Low-Poly Asset (`resources/asset/`)
A ready-to-publish stylized low-poly robot (`AssetRoot`) across three OpenUSD departments plus a procedural texture atlas:
* `resources/asset/model.usda` — Multi-part low-poly mesh (`Base_Geo`, `Body_Geo`, `Shoulder_L_Geo`, `Shoulder_R_Geo`, `Head_Geo`, `Antenna_Geo`) with `faceVarying` `primvars:st` UVs.
* `resources/asset/rig.usda` — Hierarchical `UsdSkel` rig (`Root_Jnt` → `Torso_Jnt` → `Head_Jnt`) bound via `SkelBindingAPI`.
* `resources/asset/lookdev.usda` — `UsdPreviewSurface` + `UsdUVTexture` material (`Robot_Mat`) referencing `@./textures/albedo.png@` via `MaterialBindingAPI`.
* `resources/asset/textures/albedo.png` — 256×256 stylized UV texture atlas.
* `resources/invalid.usda` — Intentionally malformed layer for sanity-check rejection tests.

### Minimalist Unit Test Fixtures (`tests/fixtures/`)
Lightweight 8-vertex cube layers (`cube_model.usda`, `cube_rig.usda`, `cube_lookdev.usda`, and `textures/albedo.png`) used for fast unit and pipeline testing.

---

## Running Tests

Run the full automated test suite (OpenUSD validation/packaging, preview renderer, and FastAPI/pipeline unit tests):

```bash
python -m pytest -v
```

Run targeted test modules:

```bash
python -m pytest tests/test_usd_core.py -v
python -m pytest tests/test_ams_pipeline.py -v
python -m pytest tests/test_preview_renderer.py -v
python -m pytest tests/test_dependency_graph.py -v
python -m pytest tests/test_asset_diff.py -v
```

---

## Project Structure

```text
usd-ams-api/
├── config/
│   └── settings.py          # Environment-driven configuration & studio USD standards
├── migrations/              # Alembic database migrations
├── output/                  # Example output
├── resources/               # Portfolio low-poly USD asset (model, rig, lookdev, texture) & invalid sample
│   ├── asset/
│   │   ├── model.usda
│   │   ├── rig.usda
│   │   ├── lookdev.usda
│   │   └── textures/albedo.png
│   └── invalid.usda
├── src/
│   ├── api/
│   │   ├── router.py        # FastAPI endpoints
│   │   └── schemas.py       # Pydantic v2 request/response models
│   ├── database/
│   │   ├── connection.py    # Async SQLAlchemy engine & session manager
│   │   ├── models.py        # Asset, Department, Version, Review, AssetDependency, MasterAssembly, AssetDependencyEdge
│   │   └── repository.py    # Database queries, recursive CTE impact queries & locking helpers
│   ├── preview/
│   │   ├── blender_script.py  # Headless bpy script for 3-point lighting & turntable frames
│   │   ├── diff_image.py      # Pillow frame extraction & labeled side-by-side PNG compositor
│   │   └── renderer.py        # PreviewRendererProtocol & BlenderPreviewRenderer (.gif / still .png)
│   ├── storage/
│   │   ├── client.py        # Boto3 / SeaweedFS S3 implementation
│   │   ├── paths.py         # Deterministic S3 key conventions & cross-asset URI parsing
│   │   └── storage.py       # StorageClientProtocol interface
│   ├── usd/
│   │   └── core.py          # OpenUSD metadata, sanity checks, dependency graph, stage diff, Component Assembly, USDZ
│   ├── worker/
│   │   ├── tasks.py         # Celery build_master task with Redis lock & NullPool DB engine
│   │   └── worker.py        # Celery app configuration
│   ├── dependencies.py      # FastAPI dependency injection & cached storage client
│   ├── exception_handler.py # Global & domain HTTP exception handlers
│   ├── exceptions.py        # Domain exception definitions
│   └── manager.py           # UsdAMS orchestration facade
├── tests/                   # Automated pytest suite & minimalist USD fixtures
│   ├── fixtures/            # Minimalist cube_model, cube_rig, cube_lookdev, and albedo texture
│   ├── test_ams_pipeline.py
│   ├── test_asset_diff.py
│   ├── test_dependency_graph.py
│   ├── test_preview_renderer.py
│   └── test_usd_core.py
├── docker-compose.yaml      # Local Postgres, SeaweedFS, and Redis stack
├── pyproject.toml           # Project metadata, dependencies, and tool config
└── server.py                # FastAPI entrypoint & lifespan management
```

## Example Output

Using the files included in `resources/assets/`, the API automatically generates this animation:

* **Master file:** [output/robot_master_v001.usda](output/robot_master_v001.usda)
* **Preview:** <br/>
![Animation generated with Blender](output/robot_master_v001_preview.gif)
