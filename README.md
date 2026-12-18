# Vast.ai Instance Automation Scripts

Zero-dependency Python (3.11+) scripts to automatically create, list, and destroy [Vast.ai](https://vast.ai) GPU instances using a local TOML config file.

## Setup

1. Copy the example config file:
   ```powershell
   Copy-Item config.example.toml config.toml
   ```
2. Edit `config.toml` and set your Vast.ai API key under `[account]` (get one at https://cloud.vast.ai/manage-keys/).
   - Alternatively, leave `api_key` blank and set the `VAST_API_KEY` environment variable.
   - `config.toml` and `.vast_instance_state.json` are ignored by `.gitignore` so your API key is not committed.
3. Adjust `[search]` (GPU model, max `$/hr`, disk, reliability) and `[instance]` (Docker image, disk size, `onstart` script, port mappings) as needed.

## Usage

### All-in-One Runner (`vast.bat`)
Use [vast.bat](file:///c:/neel-1/projects/vast-ai-setup/vast.bat) to run every phase for `dev` (Wan2.1 on RTX 5060 Ti) or `prod` (LTX-2.5 + LoRAs on RTX 5090):

```powershell
# Phase 1: Create bare-bones instance + setup SSH, packages & models
.\vast.bat dev bootstrap
.\vast.bat prod bootstrap

# Phase 2: Build & push your pre-baked Docker image (syncs scripts from running box)
.\vast.bat dev build
.\vast.bat prod build

# Phase 3: Fast provision future instances directly from your custom Docker image
.\vast.bat dev provision
.\vast.bat prod provision

# Phase 4: Generate video + timed download to your Downloads folder
.\vast.bat dev run
.\vast.bat prod run "A cinematic shot of waves crashing at golden hour"

# End-to-end (bootstrap -> generate -> download), status, and teardown
.\vast.bat dev full
.\vast.bat prod status
.\vast.bat prod destroy
```

You can also run the individual scripts directly (`create_instance.bat`, `setup_instance.bat`, `build_image.bat`, `provision_instance.bat`, `download_outputs.bat`, `list_instances.bat`, `destroy_instance.bat`).

### Preview Matching Offers (Dry Run)
```powershell
# Uses default environment (dev)
.\create_instance.bat --dry-run

# Or explicitly select dev / prod
.\create_instance.bat --env dev --dry-run
.\create_instance.bat --env prod --dry-run
```

### Create an Instance
Searches for the cheapest matching offer using the selected environment (`dev` by default, or `--env prod`), rents it, attaches your SSH public key, saves the instance ID to `.vast_instance_state.json`, and waits until SSH is ready:
```powershell
.\create_instance.bat
.\create_instance.bat --env prod
```

With CLI overrides:
```powershell
.\create_instance.bat --env dev --machine-id 0 --gpu "RTX 5060 Ti" --max-dph 0.15 --disk 80
```

### Configure SSH, Docker (on VMs), and Video-Gen Environment
Configures a `Host vast-video-dev` (or `vast-video-prod`) alias in `~/.ssh/config`, uploads `remote_setup.sh` + `test_video_gen.py`, installs `ffmpeg` / `diffusers` / `transformers` / `accelerate` (and Docker + NVIDIA Container Toolkit if running on a VM), and verifies CUDA:
```powershell
.\setup_instance.bat
.\setup_instance.bat --env prod
```

Then connect and run the lightweight 16GB-VRAM video test (`Wan2.1-T2V-1.3B-Diffusers`):
```powershell
ssh vast-video-dev
HF_HOME=/workspace/models python3 /workspace/test_video_gen.py
```

Download the generated video back to your Windows Downloads folder:
```powershell
.\download_outputs.bat
.\download_outputs.bat --all
.\download_outputs.bat --env prod
```

### Build & Push Pre-Baked Docker Images (`dev` / `prod`)
Once you're happy with your setup, set `docker.username` in `config.toml`, run `docker login`, and build/push your pre-baked `linux/amd64` image (`Dockerfile.dev` for Wan2.1, `Dockerfile.prod` for LTX-2.5):
```powershell
# Build & push dev or prod image (add --sync-from-instance to pull edited scripts from the running box first)
.\build_image.bat --env dev
.\build_image.bat --env prod --sync-from-instance
```

### Fast Provisioning Using Your Custom Image
Provisions a new `dev` or `prod` instance directly from your pushed Docker image and auto-configures `ssh vast-video-dev` / `ssh vast-video-prod` (no `setup_instance.bat` needed):
```powershell
.\provision_instance.bat --env dev --dry-run
.\provision_instance.bat --env dev
.\provision_instance.bat --env prod --download-models
```

### List Active Instances
```powershell
.\list_instances.bat
```

### Destroy Instance(s)
Destroy the most recently created instance tracked in `.vast_instance_state.json`:
```powershell
.\destroy_instance.bat
```

Unattended / automated destruction (no confirmation prompt):
```powershell
.\destroy_instance.bat -y
```

Other destroy options:
```powershell
# Destroy specific instance ID(s)
.\destroy_instance.bat --id 12345678 -y

# Destroy all instances tracked in local state
.\destroy_instance.bat --all -y

# Destroy all account instances with a specific label
.\destroy_instance.bat --label auto-vast-instance -y

# Destroy EVERY instance on the Vast.ai account
.\destroy_instance.bat --all-account
```

Use `-c path\to\other.toml` on any script to use an alternate config file.
