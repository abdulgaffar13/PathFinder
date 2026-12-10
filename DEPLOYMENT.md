# Deploying PATH FINDER from GitHub (`abdulgaffar13/PathFinder`)

This guide deploys **PATH FINDER** using **Render** (Python backend) and **Vercel** (React + Vite frontend) directly from `https://github.com/abdulgaffar13/PathFinder`.

---

## Step 1: Push the Deployment Configs to GitHub

Commit and push the deployment files (`render.yaml`, `backend/Procfile`, `frontend/vercel.json`, and cross-origin cookie/CORS updates) to `main`:

```bash
git add .
git commit -m "Add Render and Vercel deployment configuration"
git push origin main
```

---

## Step 2: Deploy the Python Backend on Render

You can deploy either via **Render Blueprint** (`render.yaml`) or manually as a **Web Service**:

### Option A — Blueprint (Fastest)
1. Go to [Render Dashboard](https://dashboard.render.com/) -> **New +** -> **Blueprint**.
2. Connect GitHub and select `abdulgaffar13/PathFinder`.
3. Render reads `render.yaml` automatically. Enter your secrets when prompted:
   - `GROQ_API_KEY`: your Groq Cloud API key
   - `CORS_ALLOWED_ORIGINS`: temporarily put `http://localhost:5173` (you will update this to your Vercel URL in Step 4)
4. Click **Apply** and wait for the build to go live (e.g. `https://pathfinder-backend.onrender.com`).
5. Verify `https://<your-render-url>.onrender.com/api/health` returns `{"success": true, "status": "healthy", ...}`.

### Option B — Manual Web Service
- **Repository**: `https://github.com/abdulgaffar13/PathFinder`
- **Root Directory**: `backend`
- **Runtime**: `Python 3`
- **Build Command**: `pip install -r requirements.txt`
- **Start Command**: `python main.py`
- **Health Check Path**: `/api/health`
- **Environment Variables**:
  - `PYTHON_VERSION` = `3.12.7`
  - `HOST` = `0.0.0.0`
  - `COOKIE_SECURE` = `true`
  - `COOKIE_SAMESITE` = `None`
  - `SECRET_KEY` = *(any strong 64-char random hex string)*
  - `GROQ_API_KEY` = *(your Groq API key)*
  - `GROQ_MODEL` = `openai/gpt-oss-20b`
  - `CORS_ALLOWED_ORIGINS` = *(your Vercel URL once created)*

> **Database persistence (PostgreSQL vs SQLite):** `render.yaml` provisions a PostgreSQL database (`pathfinder-db`) and injects `DATABASE_URL` automatically so users, sessions, and saved trips persist across Render sleeps and redeploys. If deploying manually without Blueprint, attach a PostgreSQL database (Render Postgres, Neon, or Supabase) and set `DATABASE_URL`, or attach a paid persistent disk at `/var/data` with `DB_PATH=/var/data/travel_planner.db`. Local development without `DATABASE_URL` uses SQLite automatically.

---

## Step 3: Deploy the React Frontend on Vercel

1. Go to [Vercel Dashboard](https://vercel.com/new) -> **Import Git Repository** -> select `abdulgaffar13/PathFinder`.
2. Configure the project:
   - **Framework Preset**: `Vite`
   - **Root Directory**: `frontend`
   - **Build Command**: `npm run build`
   - **Output Directory**: `dist`
3. Add **Environment Variable**:
   - `VITE_API_BASE_URL` = `https://<your-render-url>.onrender.com` *(no trailing slash)*
4. Click **Deploy** and copy your live Vercel URL (e.g. `https://path-finder-xxx.vercel.app`).

---

## Step 4: Connect CORS Between Vercel & Render

1. Return to Render Dashboard -> `pathfinder-backend` -> **Environment**.
2. Set `CORS_ALLOWED_ORIGINS` to your exact Vercel URL (comma-separated if you also keep local dev or a custom domain):
   ```text
   https://path-finder-xxx.vercel.app
   ```
3. Save changes (Render restarts automatically).
4. Open your Vercel URL, wait ~30 seconds if Render Free Tier is waking from sleep, and test **Register → Login → Plan Trip → Travel Results → RenTrip card → Save Trip → Logout**.
