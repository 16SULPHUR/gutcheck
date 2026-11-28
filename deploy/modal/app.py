from pathlib import Path

import modal

SPACE = Path(__file__).resolve().parents[2] / "space" if modal.is_local() else Path("/app/space")

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git")
    .pip_install("torch", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install("httpx", "gutcheck @ git+https://github.com/16SULPHUR/gutcheck@master")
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


@app.function(cpu=2, memory=4096, scaledown_window=300, max_containers=2)
@modal.concurrent(max_inputs=8)
@modal.asgi_app()
def web():
    from space.app import app as asgi

    return asgi
