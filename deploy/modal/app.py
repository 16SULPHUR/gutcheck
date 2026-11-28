from pathlib import Path

import modal

_here = Path(__file__).resolve()
# in the container this file sits at /root/app.py, where there is no repo to find
SPACE = _here.parents[2] / "space" if len(_here.parents) > 2 else Path("/app/space")

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git")
    .pip_install("torch", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install("httpx", "gutcheck[postgres] @ git+https://github.com/16SULPHUR/gutcheck@master")
    .env(
        {
            "HF_HOME": "/root/.cache/huggingface",
            "GUTCHECK_CONFIG": "/app/space/gutcheck.yaml",
            "SITE_ORIGINS": "https://gutcheck-blush.vercel.app,https://gutcheck.ankit.ninja",
            "SITE_ORIGIN_REGEX": "https://gutcheck-[a-z0-9-]+-16sulphurs-projects[.]vercel[.]app",
            "PYTHONPATH": "/app",
            "OMP_NUM_THREADS": "2",
            "MKL_NUM_THREADS": "2",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    .add_local_dir(SPACE, "/app/space", copy=True)
    .run_commands("cd /app && python -m space.warmup")
)

app = modal.App("gutcheck-demo", image=image)


@app.function(
    cpu=2,
    memory=4096,
    scaledown_window=300,
    max_containers=2,
    secrets=[modal.Secret.from_name("gutcheck-neon", required_keys=["GUTCHECK_STORE__URL"])],
)
@modal.concurrent(max_inputs=8)
@modal.asgi_app()
def web():
    from space.app import app as asgi

    return asgi
