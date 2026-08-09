# USD Asset Management API (usd-ams-api)

[![CI Workflow](https://github.com/BZaldua/usd-ams-api/actions/workflows/ci_workflow.yaml/badge.svg?branch=main)](https://github.com/BZaldua/usd-ams-api/actions/workflows/ci_workflow.yaml)
[![codecov](https://codecov.io/github/BZaldua/usd-ams-api/graph/badge.svg?token=UWLBV7PI2Z)](https://codecov.io/github/BZaldua/usd-ams-api)

A modern, high-performance **Pipeline Asset Management API** built to bridge DCC applications (Maya, Houdini, Blender, ...) with an automated OpenUSD versioning and rendering ecosystem. 

This project is specifically designed to abstract complex pipeline database logic from artists, allowing them to focus entirely on creation while ensuring data integrity across departments (Modeling, Animation, Lighting, etc.).

> ⚠️ **Project Status:** This repository is currently in active development. Features marked with 🛠️ are planned or partially implemented.

---

## 🚀 The Pipeline Vision

In a modern animation workflow, technical barriers stifle artistic iteration. The **usd-ams-api** functions as a centralized backbone that allows studios to deploy lightweight, unified DCC plugins. 

```mermaid
graph TD
    %% Node stiles
    classDef dcc fill:#E3F2FD,stroke:#0D47A1,stroke-width:2px,color:#000000;
    classDef api fill:#E8F5E9,stroke:#1B5E20,stroke-width:2px,color:#000000;
    classDef infra fill:#F5F5F5,stroke:#424242,stroke-width:1px,color:#000000;

    %% Connections and nodes
    DCC[DCC Plugins <br> Maya / Houdini / Blender / ...] -->|REST / JSON| API[usd-ams-api <br> FastAPI Backend]
    
    API --> DB[(Asset DB <br> PostgreSQL)]
    API --> REPO[USD Asset <br> Repository]
    API --> RENDER[Render Farm <br> Manager]

    %% Apply styles
    class DCC dcc;
    class API api;
    class DB,REPO,RENDER infra;
```

### Key Workflow Pillars:
* **Artist-First Integration:** DCC plugins query and push to this API using simple actions ("Save Next Version", "Publish Shot"), completely eliminating manual file-path errors.
* **Non-Destructive USD Versioning:** Automated management of USD layers, sublayers, and overs, abstracting the complexity of `ArResolver` contexts.
* **On-Demand Rendering:** Direct integration endpoints to trigger production renders from within the workspace context.

---

## ✨ Features

### Current Features
* **Production-Ready Core:** Built on **FastAPI** for ultra-low latency requests and native asynchronous operation.
* **Robust Database Migrations:** Fully integrated with **Alembic** and **SQLAlchemy** to manage production asset schemas dynamically.
* **Isolated Environments:** Containers configured via **Docker Compose** for instant pipeline developer onboarding.
* **Pytest Suite:** Pre-configured testing environment to guarantee endpoints don't break under heavy pipeline changes.

### 🛠️ In Active Development (Roadmap)
* [x] **Core API Infrastructure:** Asynchronous FastAPI endpoints.
* [ ] **Render Farm Dispatcher (Active):** Developing the backend schema and submission workers to interface with production render managers.
* [ ] **Job Context Tracking:** Storing metadata (frame range, camera, resolution, USD layer state) linked directly to the shot database to ensure 100% reproducible renders.
* [ ] **Automated USD Asset Validation:** Background validation using the `pxr.Usd` API before assets are cleared for rendering.

---

## 🛠️ Tech Stack

* **Backend Framework:** FastAPI (Python 3.10+)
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

1. **Phase 1: DB Schema & Infrastructure (Current):** 
   Defining core SQLAlchemy relationships between Projects, Assets, Components, and the newly added `RenderJob` tracker.

2. **Phase 2: Render Farm & USD Integration (Active Development):**
   * Implementing asynchronous workers to capture the exact USD stage snapshot at the moment of submission.
   * Developing the service layer to translate API render requests into production-ready farm command-lines.

3. **Phase 3: Automated OpenUSD Validation:**
   Integrating background processes using the native `pxr.Usd` Python API to check for missing textures or illegal overrides *before* an asset is cleared to enter the render queue.

4. **Phase 4: DCC Client Plugins:**
   Deploying lightweight Python/PySide utility code demonstrating a single-click "Publish & Render" workflow inside Autodesk Maya and SideFX Houdini.

---

Developed by **B. Zaldua** — *Pipeline / Technical Engineer Exploration Portfolio.*