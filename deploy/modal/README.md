# Run the live demo backend on Modal

Serverless: it scales to zero when idle, so credits are only spent while the demo is being used. The first request after an idle period waits a few seconds for the container to start.

The decision log lives in Neon Postgres so feedback, per-visitor recalibration and the live metrics page survive restarts and work across containers. Create the Modal secret once, with the Neon connection string (pooled, with `sslmode=require`):

```bash
modal secret create gutcheck-neon GUTCHECK_STORE__URL='postgresql://...'
```

From this folder, after `modal setup`:

```bash
cd deploy/modal
modal deploy app.py
```

Modal prints a URL like `https://<workspace>--gutcheck-demo-web.modal.run`. Check `<url>/healthz`, then set `VITE_DEMO_API=<url>` in the Vercel project (Production) and redeploy the site.

The image installs gutcheck from the `master` branch of the GitHub repo and downloads the models at build time. Only `/v1/decide`, `/v1/feedback`, `/v1/calibrate`, `/v1/stats`, `/v1/packs` and `/healthz` are reachable. Inputs are capped and rate limited per IP. The log keeps scores, verdicts, timing, a random session id and visitors' labels, never their text or the wording of their own questions. Feedback and calibration are scoped to the session, so visitors cannot change the shared model or each other's results.
