# Run the live demo backend on Modal

Serverless: it scales to zero when idle, so credits are only spent while the demo is being used. The first request after an idle period waits a few seconds for the container to start.

From this folder, after `modal setup`:

```bash
cd deploy/modal
modal deploy app.py
```

Modal prints a URL like `https://<workspace>--gutcheck-demo-web.modal.run`. Check `<url>/healthz`, then set `VITE_DEMO_API=<url>` in the Vercel project (Production) and redeploy the site.

The image installs gutcheck from the `master` branch of the GitHub repo and downloads the models at build time. Only `/v1/decide`, `/v1/packs` and `/healthz` are reachable, inputs are capped, requests are rate limited per IP, and nothing typed is stored.
