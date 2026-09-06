# USD Asset Management API (usd-ams-api)

[![CI Workflow](https://github.com/BZaldua/usd-ams-api/actions/workflows/ci_workflow.yaml/badge.svg?branch=main)](https://github.com/BZaldua/usd-ams-api/actions/workflows/ci_workflow.yaml)
[![codecov](https://codecov.io/github/BZaldua/usd-ams-api/graph/badge.svg?token=UWLBV7PI2Z)](https://codecov.io/github/BZaldua/usd-ams-api)

A modern, high-performance **Pipeline Asset Management API** built to bridge DCC applications (Maya, Houdini, Blender, ...) with an automated OpenUSD versioning, validation, and resolution ecosystem. 

This project is specifically designed to abstract complex pipeline database logic from artists, allowing them to focus entirely on creation while ensuring data integrity across departments (Modeling, Animation, LookDev, etc.) via native USD composition workflows.

> ⚠️ **Project Status:** This repository is currently in active development. Features marked with 🛠️ are planned or partially implemented.

---

## 🚀 The Pipeline Vision

In a modern animation workflow, technical barriers stifle artistic iteration. The **usd-ams-api** functions as a centralized backbone that orchestrates OpenUSD composition, non-destructive layer versions, and virtual asset resolution.

```mermaid
graph TD
    %% Node styles
    classDef dcc fill:#E3F2FD,stroke:#0D47A1,stroke-width:2px,color:#000000;
    classDef api fill:#E8F5E9,stroke:#1B5E20,stroke-width:2px,color:#000000;
    classDef infra fill:#F5F5F5,stroke:#424242,stroke-width:1px,color:#000000;

    %% Connections and nodes
    DCC[DCC Plugins <br> Maya / Houdini / Blender] -->|REST / JSON| API[usd-ams-api <br> FastAPI Backend]
    
    API --> DB[(Asset DB <br> PostgreSQL)]
    API --> REPO[USD Asset <br> Repository]
    API --> AR[Custom ArResolver <br> Context Provider]
    API --> THUMB[Automated Thumbnail <br> Microservice]

    %% Apply styles
    class DCC dcc;
    class API api;
    class DB,REPO,AR,THUMB infra;
```

### Key Workflow Pillars:
* **Artist-First Integration:** DCC plugins query and push to this API using simple actions ("Save Next Version", "Publish Asset"), completely eliminating manual file-path errors.
* **Non-Destructive USD Versioning:** Automated management of USD layers, sublayers, and overs, abstracting the complexity of scene layout composition.
* **Contextual Asset Resolution:** Functioning as the source-of-truth database backing a custom `ArResolver` to translate virtual asset identifiers into physical paths dynamically.

---

## 🛠️ Advanced Pipeline Feature: Custom Asset Resolver (Ar)

To prevent brittle hardcoded file paths (e.g., `/jobs/prod/char_v01.usd`) across different artist workstations or cloud environments, this API is architected to function as the backend orchestration layer for a custom **Pixar USD Asset Resolver (Ar)** plugin.

Instead of absolute paths, the production pipeline utilizes custom URI tokens (`ams://`) within the USD scene graphs.

---

## ✨ Features

### Current Features
* **Production-Ready Core:** Built on **FastAPI** for ultra-low latency requests and native asynchronous operation.
* **Robust Database Migrations:** Fully integrated with **Alembic** and **SQLAlchemy** to manage production asset schemas dynamically.
* **Isolated Environments:** Containers configured via **Docker Compose** for instant pipeline developer onboarding.
* **Pytest Suite:** Pre-configured testing environment to guarantee endpoints don't break under heavy pipeline changes.

### 🛠️ In Active Development
* **Native USD Metadata Extraction Ingestion:** Developing background workers that parse uploaded `.usd`/`.usda` files using official `usd-core` Python bindings to automatically index Prim hierarchies, variants, and layer dependencies directly into the database.
* **Automated Asset Sanity Validation:** Running headless background validation routines to check for invalid overrides, broken paths, or missing texture schemas *before* an asset status is flagged as "Approved".
* **Automated Viewport Thumbnail Generation:** A headless microservice that triggers a fast Hydra/Storm hardware viewport snapshot (`usdview` execution context) upon successful asset publication, saving a `.png` thumbnail preview directly to the API media server.

---

## 🛠️ Tech Stack

* **Backend Framework:** FastAPI (Python 3.10+)
* **USD Integration:** Core Pixar USD Python Bindings (`usd-core`)
* **Database & Migrations:** PostgreSQL + SQLAlchemy + Alembic
* **Environment & Deployment:** Docker & Docker Compose
* **Testing:** Pytest

---

## ⚙️ Quick Start for Pipeline TDs

### Prerequisites
* Docker & Docker Compose
* Python 3.10+ (if running locally without containers)

### 1. Clone & Environment Setup
```bash
git clone https://github.com
cd usd-ams-api
cp .env.example .env
```

### 2. Launch the Infrastructure
Deploy the required infrastructure dependencies:
```bash
docker-compose up
```

And then create a virtualenv, install dependencies, and start the app:
```bash
python -m venv env

source env/bin/activate  # On Windows use: env\Scripts\activate

pip install .[dev]
fastapi dev  # for developer mode
```
The API will be available at `http://localhost:8000`. You can explore the interactive API docs at `http://localhost:8000/docs`.

### 3. Run Tests
To ensure endpoints and business logic are stable:
```bash
pytest
```

---

## 📅 Roadmap & Next Steps

1. **Phase 1: DB Schema & Infrastructure:** 
   Defining core SQLAlchemy relationships between Projects, Assets, Components, and the newly added OpenUSD Asset Layer tracker.

2. **Phase 2: OpenUSD Core Engine Integration:**
   * Integrating `usd-core` into the ingestion endpoints to automatically parse incoming stage schemas.
   * Implementing the high-throughput `GET /api/v1/resolver/resolve` endpoint for multi-environment routing (mapping NVMe local caches vs cloud paths).

3. **Phase 3: Asset Validation & Previsuals:**
   * Automated background validation checks using native `pxr.Usd` APIs to prevent corrupt layouts from entering production pipelines.
   * Developing the automated Hydra/Storm viewport thumbnail worker to attach visual previews to the API asset manager metadata.

4. **Phase 4: DCC Client Plugins:**
   Deploying lightweight Python/PySide utility code demonstrating a single-click "Publish, Validate, and Preview" workflow embedded inside Autodesk Maya and SideFX Houdini viewports.

---

Developed by **B. Zaldua** — *Pipeline / Technical Engineer Exploration Portfolio.*