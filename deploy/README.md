# Host the live demo backend

Runs the guarded demo server (`space/`) behind Caddy with automatic HTTPS on one free VM.
Works on any Linux VM with at least 4 GB of memory, x86 or ARM.

## Free option: Oracle Cloud Always Free

Oracle's free tier allows one Ampere A1 VM with up to 2 OCPU and 12 GB of memory. Use one VM with 2 OCPU and 8 GB.

1. Create an Oracle Cloud account and stay on the free tier. Do not click "Upgrade".
2. Compute > Create instance. Image: Ubuntu 22.04 (aarch64). Shape: VM.Standard.A1.Flex, 2 OCPU, 8 GB. Add your SSH public key. If it says "out of host capacity", retry later or in another availability domain.
3. Networking > your VCN > Security List > add ingress rules for TCP 80 and 443 from `0.0.0.0/0`.
4. Add a DNS A record for your API name (for example `api.ankit.ninja`) pointing at the VM's public IP.
5. SSH in and run:

```sh
sudo iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save

sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker

git clone https://github.com/16SULPHUR/gutcheck && cd gutcheck/deploy
cp .env.example .env
docker compose up -d --build
```

The first build downloads both models and takes several minutes. Then check:

```sh
curl https://api.ankit.ninja/healthz
```

## Point the website at it

Set `VITE_DEMO_API=https://api.ankit.ninja` as a build-time environment variable wherever the site is hosted, then redeploy the site.

## Notes

- `SITE_ORIGINS` in `.env` must be the exact origin of the website, or browsers will block the demo calls.
- Oracle may reclaim an Always Free VM that stays idle for 7 days. If the demo sees little traffic, check it occasionally.
- Update: `cd gutcheck && git pull && cd deploy && docker compose up -d --build`.
