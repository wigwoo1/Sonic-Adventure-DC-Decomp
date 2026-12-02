"""Run one authored texture through the local ComfyUI-SUPIR experiment."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def build_prompt(name, side, steps, sampler, final_size, restore_cfg):
    prompt = {
        "1": node("LoadImage", image=name),
        "2": node("ImageScale", image=["1", 0], width=side, height=side,
                  upscale_method="bicubic", crop="disabled"),
        "3": node("CheckpointLoaderSimple", ckpt_name="sd_xl_base_1.0.safetensors"),
        "4": node("SUPIR_model_loader_v2", model=["3", 0], clip=["3", 1], vae=["3", 2],
                  supir_model="SUPIR-v0F_fp16.safetensors", diffusion_dtype="fp16",
                  fp8_unet=True, high_vram=False),
        "5": node("SUPIR_first_stage", SUPIR_VAE=["4", 1], image=["2", 0],
                  use_tiled_vae=True, encoder_tile_size=128, decoder_tile_size=128, encoder_dtype="fp32"),
        "6": node("SUPIR_encode", SUPIR_VAE=["5", 0], image=["5", 1],
                  use_tiled_vae=True, encoder_tile_size=128, encoder_dtype="fp32"),
        "7": node("SUPIR_conditioner", SUPIR_model=["4", 0], latents=["5", 2],
                  positive_prompt="flat abstract geometric tile, clean edges, preserve the original colors",
                  negative_prompt="photography, text, handwriting, unrelated features"),
        "8": node("SUPIR_sample", SUPIR_model=["4", 0], latents=["6", 0], positive=["7", 0], negative=["7", 1],
                  seed=411, steps=steps, cfg_scale_start=2.0, cfg_scale_end=2.0, EDM_s_churn=0,
                  s_noise=1.0, DPMPP_eta=1.0, control_scale_start=1.0, control_scale_end=1.0,
                  keep_model_loaded=False, restore_cfg=restore_cfg, sampler=sampler,
                  sampler_tile_size=128, sampler_tile_stride=64),
        "9": node("SUPIR_decode", SUPIR_VAE=["5", 0], latents=["8", 0],
                  use_tiled_vae=True, decoder_tile_size=128, decoder_dtype="fp32"),
        "10": node("SaveImage", images=["11", 0], filename_prefix="supir-authored-pattern"),
        "11": node("ImageScale", image=["9", 0], width=final_size[0], height=final_size[1],
                   upscale_method="lanczos", crop="disabled"),
        "12": node("SaveImage", images=["9", 0], filename_prefix="supir-working-resolution"),
    }
    return prompt


def fixture(path, side):
    image = Image.new("RGB", (side, side), "#10253c")
    draw = ImageDraw.Draw(image)
    for row in range(4):
        for col in range(4):
            x, y = col * side // 4, row * side // 4
            unit = side // 16
            color = ("#3ac2a7", "#ff9a4a")[(row + col) % 2]
            draw.rectangle((x + unit, y + unit, x + 3 * unit - 1, y + 3 * unit - 1), fill=color)
    image.save(path)


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


@contextmanager
def local_comfy(checkout, root, python, port):
    for directory in ('input', 'user'):
        (root / directory).mkdir(exist_ok=True)
    base = f"http://127.0.0.1:{port}"
    command = [str(python), "-B", str(checkout / "main.py"), "--listen", "127.0.0.1",
               "--port", str(port), "--disable-auto-launch", "--disable-metadata", "--offline",
               "--lowvram", "--disable-smart-memory", "--input-directory", str(root / "input"),
               "--output-directory", str(root / "images"), "--user-directory", str(root / "user")]
    child_env = dict(os.environ, PYTHONUTF8="1", HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    child_env.pop('PYTHONPATH', None)
    child_env.pop('PYTHONHOME', None)
    with (root / "comfy.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=checkout, stdout=log, stderr=subprocess.STDOUT,
                                   env=child_env, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 120
            while True:
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("ComfyUI did not start. Consult comfy.log.")
                try:
                    with urlopen(base + "/object_info/SUPIR_sample", timeout=4) as reply:
                        if "SUPIR_sample" in json.load(reply):
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(1)
            yield base, process
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)


def run_comfy_prompt(base, process, prompt, receipt, images, expected_size):
    request = Request(base + "/prompt", method="POST", data=json.dumps({"prompt": prompt}).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as reply:
            prompt_id = json.load(reply)["prompt_id"]
    except HTTPError as error:
        raise RuntimeError(error.read().decode(errors="replace")) from error
    deadline = time.monotonic() + 900
    while process.poll() is None and time.monotonic() < deadline:
        with urlopen(base + "/history/" + prompt_id, timeout=10) as reply:
            history = json.load(reply).get(prompt_id)
        if history:
            receipt.write_text(json.dumps(history, indent=2), encoding="utf-8")
            if history["status"]["status_str"] != "success":
                raise RuntimeError("Model run failed. Consult history.json and comfy.log.")
            generated = history["outputs"]["10"]["images"][0]
            path = (images / generated["subfolder"] / generated["filename"]).resolve()
            if not path.is_relative_to(images.resolve()):
                raise RuntimeError("ComfyUI reported an output outside the session folder.")
            with Image.open(path, formats=["PNG"]) as image:
                if image.size != expected_size:
                    raise RuntimeError(f"Unexpected output dimensions {image.size}")
                image.verify()
            return path
        time.sleep(2)
    raise TimeoutError("No inference result before the deadline.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True, help="Configured local ComfyUI checkout with SUPIR")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8227)
    parser.add_argument("--side", type=int, choices=(128, 256, 512), default=256)
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--source", type=Path, help="Use an existing authored PNG instead of the synthetic pattern")
    parser.add_argument("--restore-cfg", type=float, default=-1.0,
                        help="Restoration guidance for the EDM sampler")
    parser.add_argument("--sampler", choices=("RestoreEDMSampler", "TiledRestoreDPMPP2MSampler"),
                        default="TiledRestoreDPMPP2MSampler")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    if not (checkout / "main.py").is_file():
        parser.error("--checkout must contain ComfyUI's main.py")
    if not 1024 <= args.port <= 65535 or not 3 <= args.steps <= 4096:
        parser.error("Choose a port between 1024 and 65535 and between 3 and 4096 steps")
    if not -1 <= args.restore_cfg <= 20:
        parser.error("Choose restoration guidance between -1 and 20")
    if args.restore_cfg != -1 and args.sampler != "RestoreEDMSampler":
        parser.error("--restore-cfg requires --sampler RestoreEDMSampler")
    output = args.output.resolve()
    output.mkdir()
    input_folder = output / "input"
    input_folder.mkdir()
    (output / "user").mkdir()
    filename = "authored-pattern.png"
    if args.source is None:
        fixture(input_folder / filename, args.side // 2)
    else:
        with Image.open(args.source, formats=["PNG"]) as source:
            source.convert("RGB").save(input_folder / filename)
    with Image.open(input_folder / filename) as image:
        final_size = image.width * 2, image.height * 2
    prompt = build_prompt(filename, args.side, args.steps, args.sampler, final_size, args.restore_cfg)
    (output / "prompt.json").write_text(json.dumps(prompt, indent=2), encoding="utf-8")
    with local_comfy(checkout, output, sys.executable, args.port) as (base, process):
        path = run_comfy_prompt(base, process, prompt, output / "history.json", output / "images", final_size)
        print(f"Verified model output {path} with SHA-256 {digest(path)}", flush=True)


if __name__ == "__main__":
    main()
