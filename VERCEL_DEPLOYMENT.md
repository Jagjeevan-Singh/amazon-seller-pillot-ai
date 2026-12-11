# Vercel deployment preparation

The public Next.js layer can be deployed separately from the private FastAPI workspace. It must be deployed from `frontend/` with no `SELLERPILOT_API_ORIGIN`, database URL, vault key, Amazon credential, report or private dataset. Set only:

```text
NEXT_PUBLIC_SITE_URL=https://your-confirmed-domain.example
```

The domain must be replaced with the actual deployed HTTPS URL before Amazon registration. Do not upload `.env`, `.env.production`, databases, credentials, reports or `.cache`.

Build locally with `npm.cmd run build` from `frontend`. The public pages render without a backend. Keep the private dashboard on the local Windows deployment until a separately secured private hosting design is approved.
