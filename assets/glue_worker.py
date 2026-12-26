"""Isolated worker for the optional local SD 1.5 inpainting environment."""
from hashlib import sha256
import os
from pathlib import Path
import sys

pos=('soft out of focus macro image, subtle low contrast gray stain, '
     'a soft edged semi-transparent grayish patch soaked into nonwoven cloth, '
     'showing through soft fibers, soft diffuse uneven edges, faint mottled internal density, '
     'flat monochrome grayscale scan, subtle low contrast, same fabric texture')
neg=('water, glossy droplet, shiny, specular reflection, sphere, puddle, bubble, glass, shadow, '
     'blood, color, black outline, ink, hard edges, large hole, metal, logo, text, watermark, object, cartoon')


def main():
    home, work = map(Path, sys.argv[1:3])
    seed, expected = int(sys.argv[3]), sys.argv[4]
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    sys.path.insert(0, str(home / "lora01/deps"))
    from PIL import Image
    import torch
    from diffusers import StableDiffusionInpaintPipeline, DPMSolverMultistepScheduler
    from peft import LoraConfig, set_peft_model_state_dict
    from safetensors.torch import load

    if not torch.cuda.is_available():
        raise RuntimeError("未找到可用的 CUDA 显卡。")
    adapter = home / "lora01/selected"
    data = (adapter / "adapter_model.safetensors").read_bytes()
    if sha256(data).hexdigest() != expected:
        raise RuntimeError("运行期间权重发生变化，请重新生成。")
    pipe = StableDiffusionInpaintPipeline.from_pretrained(
        str(home / "sd15-inpaint"), local_files_only=True, use_safetensors=True,
        variant="fp16", torch_dtype=torch.float16)
    pipe.scheduler = DPMSolverMultistepScheduler.from_config(
        pipe.scheduler.config, algorithm_type="dpmsolver++", use_karras_sigmas=True)
    pipe.to("cuda")
    pipe.set_progress_bar_config(disable=True)
    pipe.unet.add_adapter(LoraConfig.from_pretrained(str(adapter)))
    status = set_peft_model_state_dict(pipe.unet, load(data))
    if status.unexpected_keys or any("lora_" in k for k in status.missing_keys):
        raise ValueError("LoRA 适配器与底模不匹配。")
    pipe.unet.to(dtype=torch.float16).eval()
    base = Image.open(work / "base.png").convert("RGB")
    mask = Image.open(work / "mask.png").convert("L")
    with torch.inference_mode():
        result = pipe(prompt=pos, negative_prompt=neg, image=base.resize((512, 512), Image.Resampling.BICUBIC),
                      mask_image=mask.resize((512, 512), Image.Resampling.NEAREST), width=512, height=512,
                      num_inference_steps=34, strength=.34, guidance_scale=3.,
                      generator=torch.Generator(device="cuda").manual_seed(seed))
    if any(result.nsfw_content_detected or []):
        raise RuntimeError("模型过滤了本次输出，请更换素材或种子。")
    result.images[0].convert("L").resize(base.size, Image.Resampling.LANCZOS).save(work / "result.png")


if __name__ == "__main__":
    main()
