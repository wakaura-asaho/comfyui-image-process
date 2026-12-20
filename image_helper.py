from comfy_api.latest import io, ui
from PIL import Image
from PIL.Image import Image as PILImage
from PIL.PngImagePlugin import PngInfo
import numpy as np
import torch
import folder_paths
import os
import re
import piexif
import json
from shutil import copyfile
from uuid import uuid4
from PIL.TiffImagePlugin import ImageFileDirectory_v2
from datetime import datetime

class ImageSaveHelperExt:
    @staticmethod
    def resolve_filename_prefix(
        prefix: str, image_width: int = 0, image_height: int = 0
    ) -> str:
        """
        Resolve template tokens in a filename prefix string.
        """
        if "%" not in prefix:
            return prefix

        now = datetime.now()

        def _replace_date(m: re.Match) -> str:
            fmt = m.group(1)
            # Replace longest tokens first to avoid partial matches (e.g. yy
            # inside yyyy, or mm inside MM).
            fmt = fmt.replace("yyyy", now.strftime("%Y"))
            fmt = fmt.replace("yy", now.strftime("%y"))
            fmt = fmt.replace("MM", now.strftime("%m"))
            fmt = fmt.replace("dd", now.strftime("%d"))
            fmt = fmt.replace("HH", now.strftime("%H"))
            fmt = fmt.replace("hh", now.strftime("%I"))
            fmt = fmt.replace("mm", now.strftime("%M"))
            fmt = fmt.replace("ss", now.strftime("%S"))
            return fmt

        prefix = re.sub(r"%date:([^%]+)%", _replace_date, prefix)

        prefix = prefix.replace("%year%", now.strftime("%Y"))
        prefix = prefix.replace("%month%", now.strftime("%m"))
        prefix = prefix.replace("%day%", now.strftime("%d"))
        prefix = prefix.replace("%hour%", now.strftime("%H"))
        prefix = prefix.replace("%minute%", now.strftime("%M"))
        prefix = prefix.replace("%second%", now.strftime("%S"))
        prefix = prefix.replace("%width%", str(image_width))
        prefix = prefix.replace("%height%", str(image_height))

        return prefix

    @staticmethod
    def get_save_image_path(
        filename_prefix: str,
        output_dir: str,
        image_width: int = 0,
        image_height: int = 0,
    ) -> tuple[str, str, int, str, str]:
        """
        Drop-in replacement for `folder_paths.get_save_image_path`.
        """
        resolved = ImageSaveHelperExt.resolve_filename_prefix(
            filename_prefix, image_width, image_height
        )
        return folder_paths.get_save_image_path(
            resolved, output_dir, image_width, image_height
        )

    @staticmethod
    def dump_extra_info(cls: type[io.ComfyNode] | None) -> dict[str, str] | None:
        if cls is None:
            return None
        info_dict = {}
        if cls.hidden.extra_pnginfo:
            for x in cls.hidden.extra_pnginfo:
                info_dict[x] = json.dumps(cls.hidden.extra_pnginfo[x])
        return info_dict

    @staticmethod
    def create_metadata_exif(cls: type[io.ComfyNode] | None) -> bytes | None:
        if cls is None:
            return None
        exif_dict = {"Exif": {}}
        info_dict = {}
        if cls.hidden.prompt:
            info_dict = {"prompt": cls.hidden.prompt}
        if cls.hidden.extra_pnginfo:
            info_dict.update(ImageSaveHelperExt.dump_extra_info(cls))
        exif_dict["Exif"][piexif.ExifIFD.UserComment] = json.dumps(info_dict).encode(
            "utf-8"
        )
        return piexif.dump(exif_dict)

    @staticmethod
    def create_metadata_png(cls: type[io.ComfyNode] | None) -> PngInfo | None:
        if cls is None:
            return None
        pnginfo = PngInfo()
        if cls.hidden.prompt:
            pnginfo.add_text("prompt", json.dumps(cls.hidden.prompt))
        if cls.hidden.extra_pnginfo:
            for x in cls.hidden.extra_pnginfo:
                pnginfo.add_text(x, json.dumps(cls.hidden.extra_pnginfo[x]))
        return pnginfo

    @staticmethod
    def create_metadata_tiff(cls: type[io.ComfyNode] | None) -> ImageFileDirectory_v2 | None:
        if cls is None:
            return None

        tiffinfo = ImageFileDirectory_v2()
        info_dict = {}
        if cls.hidden.prompt:
            info_dict["prompt"] = cls.hidden.prompt
        if cls.hidden.extra_pnginfo:
            info_dict.update(ImageSaveHelperExt.dump_extra_info(cls))
        tiffinfo[270] = json.dumps(info_dict)
        return tiffinfo

    @staticmethod
    def get_save_result(
        image: torch.Tensor, mask: torch.Tensor | None, mode: str, file: str,
        folder: str, input_folder: str | None, subfolder: str, options: dict,
    ) -> ui.SavedResult:
        pixels = np.clip(255 * image.detach().cpu().numpy(), 0, 255).astype(np.uint8)
        img = Image.fromarray(pixels[..., 0] if pixels.shape[-1] == 1 else pixels).convert(mode)
        if mask is not None:
            alpha = np.clip(255 * mask.detach().cpu().numpy(), 0, 255).astype(np.uint8)
            img.putalpha(Image.fromarray(alpha).resize(img.size, Image.Resampling.LANCZOS))

        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, file)
        img.save(path, **options)
        if input_folder:
            os.makedirs(input_folder, exist_ok=True)
            target = os.path.join(input_folder, file)
            if os.path.exists(target):
                stem, ext = os.path.splitext(target)
                target = f"{stem}{uuid4().hex}{ext}"
            copyfile(path, target)

        if file.endswith((".tiff", ".tga")):
            preview = f"ComfyUI_temp_{uuid4().hex}.png"
            img.save(os.path.join(folder_paths.get_temp_directory(), preview))
            return ui.SavedResult(preview, "", io.FolderType.temp)
        return ui.SavedResult(file, subfolder, io.FolderType.output)

    @staticmethod
    def to_pillow_image(image: torch.Tensor, number: int = 0) -> PILImage:
        """
        Explicitly extract an image from the tensor batch.
        """
        img_np = image.cpu().numpy()

        # (B, H, W, C)
        if img_np.ndim == 4:
            if img_np.shape[0] > 0:
                number = max(0, min(number, img_np.shape[0] - 1))
                img_np = img_np[number]

        if img_np.dtype in (np.float32, np.float64):
            img_np = np.clip(img_np * 255, 0, 255).astype(np.uint8)

        if img_np.ndim == 3:
            if img_np.shape[2] == 4:
                pil_image = Image.fromarray(img_np, mode="RGBA")
            elif img_np.shape[2] == 3:
                pil_image = Image.fromarray(img_np, mode="RGB")
            else:
                pil_image = Image.fromarray(img_np.squeeze(), mode="L")
        else:
            pil_image = Image.fromarray(img_np, mode="L")

        return pil_image

    @staticmethod
    def to_pillow_images(image: torch.Tensor) -> list[PILImage]:
        """
        Convert the tensor batch to pillow image batch.
        """
        img_np = image.detach().cpu().numpy()

        if img_np.ndim == 3:
            img_np = img_np[None, ...]  # to (1, H, W, C)
        elif img_np.ndim == 2:
            img_np = img_np[None, ..., None]  # to (1, H, W, 1)

        images = []
        if img_np.ndim == 4:
            for img in img_np:
                if img.dtype in (np.float32, np.float64):
                    img = np.clip(img * 255, 0, 255).astype(np.uint8)

                if img.ndim == 3:
                    if img.shape[2] == 4:
                        pil_image = Image.fromarray(img, mode="RGBA")
                    elif img.shape[2] == 3:
                        pil_image = Image.fromarray(img, mode="RGB")
                    else:
                        pil_image = Image.fromarray(img.squeeze(), mode="L")
                else:
                    pil_image = Image.fromarray(img, mode="L")

                images.append(pil_image)

        return images
