import os
from typing import Any

import folder_paths
import torch
from comfy_api.latest import io, ui

from .define import define
from .image_helper import ImageSaveHelperExt as Save


FORMAT_FIELDS = {
    "png": "disable_metadata join_alpha invert_alpha dpi compress_level",
    "jpg": "disable_metadata dpi quality",
    "webp": "disable_metadata join_alpha invert_alpha quality",
    "tiff": "disable_metadata join_alpha invert_alpha dpi tiff_compression",
    "bmp": "bit_depth join_alpha invert_alpha dpi",
    "tga": "tga_rle join_alpha invert_alpha",
    "avif": "join_alpha invert_alpha dpi quality speed",
}
TIFF_OPTIONS = [
    "none",
    "tiff_lzw",
    "tiff_deflate",
    "tiff_adobe_deflate",
    "packbits",
    "jpeg",
    "tiff_jpeg",
    "tiff_ccitt",
]


def fields(names: str, fmt: str = "", dynamic: bool = False) -> list[io.Input]:
    controls = {
        "images": io.Image.Input("images"),
        "masks": io.Mask.Input("masks", display_name="Alpha Masks", optional=True),
        "icc_profile": io.Custom("ICC_PROFILE").Input("icc_profile", optional=True),
        "filename_prefix": io.String.Input("filename_prefix", default=define.default_file_name),
        "save_to_input_folder": io.Boolean.Input("save_to_input_folder", default=False),
        "format": io.Combo.Input("format", options=list(FORMAT_FIELDS), default="png"),
        "disable_metadata": io.Boolean.Input("disable_metadata", default=dynamic or not fmt),
        "join_alpha": io.Boolean.Input(
            "join_alpha", default=False, tooltip="Apply the connected mask. BMP requires 32bit."
        ),
        "invert_alpha": io.Boolean.Input("invert_alpha", default=False),
        "dpi": io.Int.Input("dpi", default=define.printing_dpi, min=1, max=600),
        "quality": io.Int.Input(
            "quality", default={"jpg": 95, "avif": 80}.get(fmt, 90), min=0 if fmt == "avif" else 1, max=100
        ),
        "speed": io.Int.Input("speed", default=6, min=0, max=10),
        "compress_level": io.Int.Input("compress_level", default=4, min=0, max=9),
        "bit_depth": io.Combo.Input("bit_depth", options=["24bit", "32bit"], default="24bit"),
        "tiff_compression": io.Combo.Input("tiff_compression", options=TIFF_OPTIONS, default="none"),
        "tga_rle": io.Boolean.Input("tga_rle", default=True),
        "rle": io.Boolean.Input("rle", default=True),
    }
    selected = [controls[name] for name in names.split()]
    for control in selected:
        if dynamic:
            control.optional = True
        if not control.display_name:
            control.display_name = {
                "icc_profile": "ICC Profile",
                "dpi": "DPI",
                "tiff_compression": "TIFF Compression",
                "tga_rle": "TGA RLE Compression",
                "join_alpha": "Join Alpha Channel",
                "compress_level": "Compression Level",
                "rle": "RLE Compression",
            }.get(control.id, control.id.replace("_", " ").title())
    return selected


def encoding(node: type[io.ComfyNode], fmt: str, settings: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    dpi = settings.get("dpi", define.printing_dpi)
    options = {} if fmt in ("webp", "tga") else {"dpi": (dpi, dpi)}
    metadata = not settings.get("disable_metadata", True)
    mode = "RGBA" if settings.get("join_alpha") else "RGB"
    if fmt == "png":
        mode = "RGBA"
        options["compress_level"] = settings.get("compress_level", 4)
        if metadata:
            options["pnginfo"] = Save.create_metadata_png(node)
    elif fmt in ("jpg", "webp"):
        mode = "RGB" if fmt == "jpg" else "RGBA"
        options["quality"] = settings.get("quality", 90)
        if fmt == "jpg":
            options["optimize"] = True
        if metadata:
            options["exif"] = Save.create_metadata_exif(node)
    elif fmt == "tiff":
        compression = settings.get("tiff_compression", "none")
        options["compression"] = compression
        mode = "1" if compression == "tiff_ccitt" else settings.get("mode", "RGBA")
        if metadata:
            options["tiffinfo"] = Save.create_metadata_tiff(node)
    elif fmt == "bmp":
        mode = "RGBA" if settings.get("bit_depth", "24bit") == "32bit" else "RGB"
    elif fmt == "tga":
        mode = settings.get("mode", mode)
        if settings.get("tga_rle", True):
            options["compression"] = "tga_rle"
    elif fmt == "avif":
        options.update(quality=settings.get("quality", 80), speed=settings.get("speed", 6))
    else:
        raise ValueError("Unsupported image format")
    return mode, options


class SaveImageAdvancedCustom(io.ComfyNode):
    fixed_format = ""

    @classmethod
    def define_schema(cls) -> io.Schema:
        options = [io.DynamicCombo.Option(fmt, fields(names, fmt, True)) for fmt, names in FORMAT_FIELDS.items()]
        return io.Schema(
            node_id="SaveImageAdvancedCustom",
            display_name="Save Image Advanced (Wakaura)",
            category=define.author,
            inputs=[
                *fields("images masks icc_profile filename_prefix save_to_input_folder"),
                io.DynamicCombo.Input("format", options=options, display_name="Format"),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
            accept_all_inputs=True,
        )

    @classmethod
    def execute(
        cls,
        images: torch.Tensor,
        format: dict[str, Any] | str = "png",
        masks: torch.Tensor | None = None,
        icc_profile: bytes | None = None,
        filename_prefix: str = define.default_file_name,
        save_to_input_folder: bool = False,
        **kwargs: Any,
    ) -> io.NodeOutput:
        settings = dict(kwargs)
        legacy_format = isinstance(format, str) or any(
            key in kwargs for key in ("join_alpha", "dpi", "compress_level")
        )
        if isinstance(format, dict):
            settings.update({k: v for k, v in format.items() if v is not None})
            format = format["format"]
        if format in ("bmp", "tga") and legacy_format and not cls.fixed_format:
            settings.setdefault("bit_depth", "32bit")
            settings["mode"] = "RGBA"
        mode, options = encoding(cls, format, settings)
        if format not in ("bmp", "tga") and icc_profile is not None:
            options["icc_profile"] = icc_profile
        folder, name, counter, subfolder, _ = Save.get_save_image_path(
            filename_prefix, folder_paths.get_output_directory(), images.shape[2], images.shape[1]
        )
        input_folder = (
            os.path.join(folder_paths.get_input_directory(), subfolder) if save_to_input_folder else None
        )
        results = []
        for index, image in enumerate(images):
            mask = None
            if mode == "RGBA" and settings.get("join_alpha") and masks is not None and masks.numel():
                mask = masks if masks.ndim == 2 else masks[min(index, len(masks) - 1)]
                if settings.get("invert_alpha"):
                    mask = 1.0 - mask
            filename = name.replace("%batch_num%", str(index))
            file = f"{filename}_{counter + index:05}_.{format}"
            results.append(Save.get_save_result(image, mask, mode, file, folder, input_folder, subfolder, options))
        return io.NodeOutput(ui=ui.SavedImages(results))


class LegacySaver(SaveImageAdvancedCustom):
    layout = "images filename_prefix"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id=cls.__name__,
            display_name=f"Save Image {'Advanced ' if 'Advanced' in cls.__name__ else ''}({cls.fixed_format.upper() or 'Legacy'})",
            category=define.author,
            inputs=fields(cls.layout, cls.fixed_format),
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
            is_deprecated=True,
        )

    @classmethod
    def execute(cls, images: torch.Tensor, **kwargs: Any) -> io.NodeOutput:
        if cls.fixed_format:
            kwargs["format"] = cls.fixed_format
            if "save_to_input_folder" not in cls.layout:
                kwargs.update(dpi=define.screen_dpi, quality=85 if cls.fixed_format == "avif" else 95)
                if cls.fixed_format == "tiff":
                    kwargs["join_alpha"] = kwargs.get("masks") is not None
                    kwargs["mode"] = "RGBA" if kwargs["join_alpha"] else "RGB"
                if cls.fixed_format == "bmp":
                    kwargs["bit_depth"] = "24bit"
            if "rle" in kwargs:
                kwargs["tga_rle"] = kwargs.pop("rle")
        return super().execute(images, **kwargs)


class SaveImageAdvancedLegacy(LegacySaver):
    layout = "images masks icc_profile disable_metadata join_alpha invert_alpha dpi compress_level quality tiff_compression tga_rle format filename_prefix save_to_input_folder"


class SaveImageJPG(LegacySaver):
    fixed_format = "jpg"


class SaveImageAdvancedJPG(SaveImageJPG):
    layout = "images disable_metadata filename_prefix dpi quality save_to_input_folder"


class SaveImageBMP(LegacySaver):
    fixed_format = "bmp"


class SaveImageAdvancedBMP(SaveImageBMP):
    layout = "images masks bit_depth join_alpha invert_alpha filename_prefix dpi save_to_input_folder"


class SaveImageTIFF(LegacySaver):
    fixed_format = "tiff"
    layout = "images masks filename_prefix"


class SaveImageAdvancedTIFF(SaveImageTIFF):
    layout = "images masks disable_metadata join_alpha invert_alpha filename_prefix dpi tiff_compression save_to_input_folder"


class SaveImageTGA(LegacySaver):
    fixed_format = "tga"


class SaveImageAdvancedTGA(SaveImageTGA):
    layout = "images masks rle join_alpha invert_alpha filename_prefix save_to_input_folder"


class SaveImageAVIF(LegacySaver):
    fixed_format = "avif"


class SaveImageAdvancedAVIF(SaveImageAVIF):
    layout = "images masks join_alpha invert_alpha filename_prefix dpi quality speed save_to_input_folder"
