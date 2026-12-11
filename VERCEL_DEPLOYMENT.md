# Vercel deployment preparation

The repository now contains a Vercel multi-service configuration. It defines a public `frontend` service and a `backend` service reachable only through the explicit `/local-api/*` rewrite. The backend is not otherwise public. `backend/main.py` is the standard FastAPI entrypoint and re-exports the existing `sellerpilot.main:app` application. The root and backend `pyproject.toml` files both declare the entrypoint for Vercel builders that resolve configuration at either level.

The frontend and backend do not call each other through a private hostname; browser requests use same-origin `/local-api/*` paths. Therefore no Vercel service binding is required. If a future server-side service call is added, declare its binding on the calling service rather than hardcoding a hostname.

For a public-only deployment, deploy `frontend/` as a separate project instead. It must have no backend, database URL, vault key, Amazon credential, report or private dataset. Set only:

```text
NEXT_PUBLIC_SITE_URL=https://your-confirmed-domain.example
```

The domain must be replaced with the actual deployed HTTPS URL before Amazon registration. Do not upload `.env`, `.env.production`, databases, credentials, reports or `.cache`.

Build locally with `npm.cmd run build` from `frontend`. The public pages render without a backend. Keep the private dashboard on the local Windows deployment until a separately secured private hosting design is approved.

For the multi-service configuration, test with `vercel dev` from the repository root. Configure the backend's database and encrypted credential storage only in Vercel environment settings if you intentionally choose to host the private workspace; do not upload `.env` or local data files. Vercel deployment does not make Amazon API synchronization or persistent local PostgreSQL storage available automatically.
