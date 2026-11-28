# Run the demo server on Zoho Catalyst AppSail

AppSail allows at most 2048 MB of memory, so this runs in prompt-guard-only mode (`DEMO_PACKS_ONLY=1`): one model is loaded, and requests without `packs` are refused.

## 1. Build and push the image (on your laptop, with Docker)

Create a free Docker Hub account and a repository named `gutcheck-demo`. Then, from the repo root:

```sh
docker login
docker build --platform linux/amd64 -t <dockerhub-user>/gutcheck-demo:1 space
docker push <dockerhub-user>/gutcheck-demo:1
```

The build downloads the model, so it takes several minutes. AppSail only runs linux/amd64 images.

## 2. Create the AppSail service

1. Catalyst console > Settings > Integrations: add your Docker Hub credentials.
2. Serverless > AppSail > Deploy from Console > Docker Image.
3. Image URL: `docker.io/<dockerhub-user>/gutcheck-demo:1`, with the Docker Hub credential.
4. Advanced: port `7860`, memory `2048 MB`.
5. Environment variables:
   - `DEMO_PACKS_ONLY` = `1`
   - `SITE_ORIGINS` = `https://gutcheck.ankit.ninja`
6. Deploy, then open `<appsail-url>/healthz`.

## 3. Point the website at it

Set `VITE_DEMO_API=<appsail-url>` as a build variable where the site is hosted and redeploy.

## Limits to expect

- Instances scale down after 5 minutes idle, so the first request afterwards waits for the model to load. Requests must finish within 30 seconds.
- If the instance is killed for memory, the logs show it and the demo needs a host with more than 2 GB.
