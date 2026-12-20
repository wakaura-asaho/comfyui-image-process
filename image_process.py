from collections.abc import Iterator
from comfy_api.latest import io, ui
import numpy as np
import logging
import time
import scipy.ndimage as nd
from PIL import Image, ImageCms
from skimage.color import rgb2lab, rgb2hsv, hsv2rgb
import torch
import folder_paths
import os
import cv2
from .image_helper import ImageSaveHelperExt
from .define import define

logger = logging.getLogger(define.logger_name)

def color_frames(
    image: torch.Tensor, mask: torch.Tensor | None, embedded: bool = False
) -> Iterator[tuple[np.ndarray, np.ndarray | None]]:
    masks = mask.detach().cpu().numpy() if mask is not None and mask.numel() else None
    for index, frame in enumerate(ImageSaveHelperExt.to_pillow_images(image)):
        alpha = None
        if masks is not None:
            raw = masks[min(index, len(masks) - 1)] if masks.ndim == 3 else masks
            alpha = raw.astype(np.float32)
            if alpha.max() > 1:
                alpha = np.clip(alpha / 255, 0, 1)
            if alpha.shape != (frame.height, frame.width):
                resized = Image.fromarray((alpha * 255).astype(np.uint8)).resize(frame.size, Image.Resampling.LANCZOS)
                alpha = np.asarray(resized, dtype=np.float32) / 255
        elif embedded and "A" in frame.getbands():
            alpha = np.asarray(frame.getchannel("A"), dtype=np.float32) / 255
        yield np.array(frame.convert("RGB"), dtype=np.float32) / 255, alpha


def color_output(rgb: np.ndarray, alpha: np.ndarray | None) -> tuple[torch.Tensor, torch.Tensor]:
    if alpha is not None:
        rgb = np.concatenate((rgb, alpha[..., None]), axis=-1)
    pixels = np.clip(rgb * 255, 0, 255).astype(np.uint8)
    mask = torch.from_numpy(alpha) if alpha is not None else torch.zeros(rgb.shape[:2], dtype=torch.float32)
    return torch.from_numpy(pixels.astype(np.float32) / 255), mask


def stack_frames(frames: list[tuple[torch.Tensor, torch.Tensor]]) -> io.NodeOutput:
    images, masks = zip(*frames)
    return io.NodeOutput(torch.stack(images), torch.stack(masks))


class ColorPatchFlatten(io.ComfyNode):
    """
    Flatten HSV values across a color patch within a given tolerance.
    """

    debug_header = "[ComfyUI-ColorPatchFlatten]"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="ColorPatchFlatten",
            display_name="Color Patch Flatten",
            category=define.author,
            is_experimental=True,
            description="Flatten HSV values across a color patch within a given tolerance.",
            inputs=[
                io.Image.Input(
                    id="image",
                    display_name="Image",
                    tooltip="The image to be processed.",
                ),
                io.Mask.Input(
                    id="mask",
                    display_name="Alpha Mask",
                    tooltip="Optional alpha channel mask.",
                    optional=True,
                ),
                io.Float.Input(
                    id="flatten_tolerance",
                    display_name="Flatten Tolerance",
                    tooltip="How different colors can be conisdered as a same color patch.\nLarger number means weaker flattening effect.",
                    step=0.01,
                    round=0.01,
                    default=0.05,
                    max=1.0,
                    min=0.00,
                ),
                io.Boolean.Input(id="flatten_hue", display_name="H", default=True),
                io.Boolean.Input(
                    id="flatten_saturation", display_name="S", default=True
                ),
                io.Boolean.Input(
                    id="flatten_brightness", display_name="V", default=True
                ),
            ],
            outputs=[
                io.Image.Output(id="output", display_name="OUTPUT"),
                io.Mask.Output(id="mask", display_name="ALPHA"),
            ],
        )

    @classmethod
    def execute(
        cls,
        image: torch.Tensor,
        mask: torch.Tensor | None = None,
        flatten_tolerance: float = 0.05,
        flatten_hue: bool = True,
        flatten_saturation: bool = True,
        flatten_brightness: bool = True,
        **kwargs,
    ) -> io.NodeOutput:
        frames = []
        for rgb_np, alpha_f32 in color_frames(image, mask):
            if flatten_tolerance > 0 and (
                flatten_hue or flatten_saturation or flatten_brightness
            ):
                hsv_np = rgb2hsv(rgb_np)

                # Determine patch for mean calculation
                if alpha_f32 is not None:
                    mask_indices = alpha_f32 > 0.05
                    if np.any(mask_indices):
                        mean_hsv = np.mean(hsv_np[mask_indices], axis=0)
                    else:
                        mean_hsv = np.mean(hsv_np.reshape(-1, 3), axis=0)
                else:
                    mean_hsv = np.mean(hsv_np.reshape(-1, 3), axis=0)

                # Flatten
                if flatten_hue:
                    h_diff = np.abs(hsv_np[..., 0] - mean_hsv[0])
                    # Circular hue diff
                    h_diff = np.minimum(h_diff, 1.0 - h_diff)
                    hsv_np[..., 0] = np.where(
                        h_diff <= flatten_tolerance, mean_hsv[0], hsv_np[..., 0]
                    )

                if flatten_saturation:
                    s_diff = np.abs(hsv_np[..., 1] - mean_hsv[1])
                    hsv_np[..., 1] = np.where(
                        s_diff <= flatten_tolerance, mean_hsv[1], hsv_np[..., 1]
                    )

                if flatten_brightness:
                    v_diff = np.abs(hsv_np[..., 2] - mean_hsv[2])
                    hsv_np[..., 2] = np.where(
                        v_diff <= flatten_tolerance, mean_hsv[2], hsv_np[..., 2]
                    )

                rgb_np = hsv2rgb(hsv_np)

            frames.append(color_output(rgb_np, alpha_f32))
        return stack_frames(frames)


class ColorPatchMerge(io.ComfyNode):
    """
    Groups similar colors and replaces them with their local average.
    """

    debug_header = "[ComfyUI-ColorPatchMerge]"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="ColorPatchMerge",
            display_name="Color Patch Merge",
            category=define.author,
            is_experimental=True,
            description="Groups similar colors and replaces them with their local averages.",
            inputs=[
                io.Image.Input(
                    id="image",
                    display_name="Image",
                    tooltip="The image to be processed.",
                ),
                io.Mask.Input(
                    id="mask",
                    display_name="Alpha Mask",
                    tooltip="Optional alpha channel mask.",
                    optional=True,
                ),
                io.Float.Input(
                    id="merge_tolerance",
                    display_name="Merge Tolerance",
                    tooltip="How different colors can be to stay in the same group.",
                    step=0.01,
                    round=0.01,
                    default=0.05,
                    max=1.0,
                    min=0.00,
                ),
                io.Int.Input(
                    id="neighborhood",
                    display_name="Neighborhood",
                    tooltip="The neighborhood size (diameter) for the bilateral filter.\nUsed for 'Smooth' merging solution.",
                    step=1,
                    default=3,
                    max=31,
                    min=3,
                ),
                io.Int.Input(
                    id="min_area",
                    display_name="Minimal Area",
                    tooltip="The minimum area size for color patches.\nUsed for 'Unify' merging solution.",
                    step=1,
                    default=20,
                    max=1024,
                    min=2,
                ),
                io.Int.Input(
                    id="iterations",
                    display_name="Iterations",
                    tooltip="Number of growth iterations for color patches.\nMore iterations result in larger, more uniform color regions.\nUsed for 'Unify' merging solution.",
                    step=1,
                    default=2,
                    max=16,
                    min=1,
                ),
                io.Boolean.Input(
                    id="use_lab",
                    display_name="Use Lab Colors",
                    tooltip="Convert RGB space to Lab colors.",
                    default=True,
                ),
                io.Combo.Input(
                    id="merge_solution",
                    display_name="Merge Solution",
                    tooltip="How to handle the color merging.",
                    options=["Smooth", "Unify"],
                    default="Smooth",
                ),
            ],
            outputs=[
                io.Image.Output(id="output", display_name="OUTPUT"),
                io.Mask.Output(id="mask", display_name="ALPHA"),
            ],
        )

    @classmethod
    def unify_colors(
        cls,
        rgb_np: np.ndarray,
        tolerance: float = 8.0,
        min_area: int = 20,
        iterations: int = 2,
        use_lab: bool = True,
    ) -> np.ndarray:
        orig = rgb_np.astype(np.float32)

        if use_lab:
            data_for_quant = rgb2lab(orig)
        else:
            data_for_quant = orig * 255.0

        # Coarser quantization
        q = (data_for_quant / tolerance).astype(np.int32)

        if use_lab:
            flat_colors = q[..., 0] + q[..., 1] * 1000 + q[..., 2] * 1000000
        else:
            flat_colors = q[..., 0] + q[..., 1] * 300 + q[..., 2] * 90000

        # Cap the growth footprint size to avoid performance issues
        footprint_size = min(min_area, 32)
        structure = np.ones((footprint_size, footprint_size), dtype=np.int32)
        connected = flat_colors.copy()

        for _ in range(iterations):
            dilated = nd.grey_dilation(connected, footprint=structure)
            connected = np.where(
                dilated == flat_colors, flat_colors, dilated
            )  # Grow regions

        labels, num_features = nd.label(
            connected, structure=np.ones((3, 3), dtype=np.int32)
        )

        index = np.arange(1, num_features + 1)
        mean_r = nd.mean(orig[..., 0], labels, index)
        mean_g = nd.mean(orig[..., 1], labels, index)
        mean_b = nd.mean(orig[..., 2], labels, index)
        means = np.column_stack((mean_r, mean_g, mean_b))

        lookup_table = np.vstack(([0, 0, 0], means))
        flattened = lookup_table[labels]

        # protect small areas or high-gradient (edge) pixels
        if min_area > 1:
            counts = nd.sum(np.ones_like(labels), labels, index)

            lookup_counts = np.zeros(num_features + 1, dtype=counts.dtype)
            lookup_counts[1:] = counts

            large_mask = lookup_counts[labels] >= min_area
            large_mask = large_mask[..., None]

            # high local variance areas keep original
            gray = np.dot(orig[..., :3], [0.299, 0.587, 0.114])
            local_var = nd.generic_filter(gray, np.var, size=3)
            edge_mask = local_var > np.percentile(
                local_var, 85
            )  # Top ~15% variance = edges

            result = np.where(large_mask & ~edge_mask[..., None], flattened, orig)
        else:
            result = flattened

        return result

    @classmethod
    def smooth_colors(
        cls, rgb_np: np.ndarray, tolerance: float = 0.05, neighborhood: int = 3
    ) -> np.ndarray:
        simplified = cv2.bilateralFilter(
            (rgb_np * 255).astype(np.uint8),
            d=neighborhood,
            sigmaColor=tolerance * 255,
            sigmaSpace=neighborhood * 2,
        )
        return simplified.astype(np.float32) / 255.0

    @classmethod
    def execute(
        cls,
        image: torch.Tensor,
        mask: torch.Tensor | None = None,
        merge_tolerance: float = 0.01,
        neighborhood: int = 3,
        min_area: int = 3,
        iterations: int = 2,
        use_lab: bool = True,
        merge_solution: str = "Smooth",
        **kwargs,
    ) -> io.NodeOutput:
        frames = []
        for rgb_np, alpha_f32 in color_frames(image, mask):
            if merge_tolerance > 0:
                if merge_solution == "Smooth" and neighborhood > 0:
                    rgb_np = cls.smooth_colors(rgb_np, merge_tolerance, neighborhood)
                elif merge_solution == "Unify" and min_area > 0:
                    # Scale tolerance appropriately for the unify_colors method
                    # (default merge_tolerance is 0.05, so * 255 gives ~12.75, which
                    # is reasonable for LAB 0-100 or RGB 0-255 ranges).
                    rgb_np = cls.unify_colors(
                        rgb_np, merge_tolerance * 255, min_area, iterations, use_lab
                    )
            else:
                logger.info(
                    f"{cls.debug_header} Tolerance is set to zero. The process will be skipped."
                )

            frames.append(color_output(rgb_np, alpha_f32))
        return stack_frames(frames)


class ChromaStabilizer(io.ComfyNode):
    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="ChromaStabilizer",
            display_name="Chroma Stabilizer",
            category=define.author,
            description="Smooth chroma while keeping luma, to reduce hue jitter before upscale.",
            inputs=[
                io.Image.Input(id="image", display_name="Image"),
                io.Int.Input(id="diameter", display_name="Diameter", default=7, min=3, max=31, step=2),
                io.Float.Input(id="sigma_color", display_name="Sigma Color", default=18.0, min=1.0, max=80.0, step=0.5),
                io.Float.Input(id="sigma_space", display_name="Sigma Space", default=7.0, min=1.0, max=40.0, step=0.5),
            ],
            outputs=[io.Image.Output(id="output", display_name="OUTPUT")],
        )

    @classmethod
    def execute(
        cls,
        image: torch.Tensor,
        diameter: int = 7,
        sigma_color: float = 18.0,
        sigma_space: float = 7.0,
        **kwargs,
    ) -> io.NodeOutput:
        if diameter % 2 == 0:
            diameter += 1
        pil_images = ImageSaveHelperExt.to_pillow_images(image)
        output_images = []
        for pil_image in pil_images:
            rgb = np.array(pil_image.convert("RGB"), dtype=np.uint8)
            ycrcb = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)
            y, cr, cb = cv2.split(ycrcb)
            cr = cv2.bilateralFilter(cr, diameter, sigma_color, sigma_space)
            cb = cv2.bilateralFilter(cb, diameter, sigma_color, sigma_space)
            out = cv2.cvtColor(cv2.merge([y, cr, cb]), cv2.COLOR_YCrCb2RGB)
            output_images.append(torch.from_numpy(out.astype(np.float32) / 255.0))
        return io.NodeOutput(torch.stack(output_images, dim=0))


class AchromaticStabilizer(io.ComfyNode):
    """
    Fix achromatic color instability from AI-generated images.

    Replace low-chroma pixels with optionally smoothed grey values.
    """

    debug_header = "[ComfyUI-AchromaticStabilizer]"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="AchromaticStabilizer",
            display_name="Achromatic Stabilizer",
            category=define.author,
            is_experimental=True,
            description="Neutralize pixels with a small RGB channel spread and optionally smooth their brightness.",
            inputs=[
                io.Image.Input(
                    id="image",
                    display_name="Image",
                    tooltip="The image to be processed.",
                ),
                io.Mask.Input(
                    id="mask",
                    display_name="Alpha Mask",
                    tooltip="Optional alpha channel mask.\nIf provided and preserve_alpha is True, this mask will be used as the alpha channel.",
                    optional=True,
                ),
                io.Boolean.Input(
                    id="smooth",
                    display_name="Smooth Transitions",
                    tooltip="Whether to apply a smoothing filter to the corrected areas.",
                    default=True,
                ),
                io.Float.Input(
                    id="sat_threshold",
                    display_name="Saturation Threshold",
                    tooltip="Maximum RGB channel spread for neutral correction.",
                    step=0.01,
                    round=0.01,
                    default=0.08,
                    max=1.0,
                    min=0.0,
                ),
                io.Int.Input(
                    id="kernel_size",
                    display_name="Smoothing Kernel Size",
                    tooltip="The size of the smoothing kernel to apply.",
                    default=3,
                    max=15,
                    min=1,
                ),
                io.Boolean.Input(
                    id="preserve_alpha",
                    display_name="Preserve Alpha",
                    tooltip="Whether to preserve the alpha channel during processing.",
                    default=True,
                ),
                io.Boolean.Input(
                    id="invert_alpha",
                    display_name="Invert Alpha",
                    tooltip="Whether to invert the alpha channel before saving.",
                    default=False,
                ),
            ],
            outputs=[
                io.Image.Output(id="output", display_name="OUTPUT"),
                io.Mask.Output(id="mask", display_name="ALPHA"),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, *args, **kwargs) -> int:
        """Fingerprint inputs for caching and consistent evaluation.

        The node does not use branch selection, so use the alpha-preserve
        and smoothing options to distinguish inputs.
        """
        preserve_alpha = bool(kwargs.get("preserve_alpha", False))
        smooth = bool(kwargs.get("smooth", False))
        sat_threshold = float(kwargs.get("sat_threshold", 0.08))
        kernel_size = int(kwargs.get("kernel_size", 3))
        mask = kwargs.get("mask")
        mask_id = id(mask) if mask is not None else 0
        return (
            hash((preserve_alpha, smooth, sat_threshold, kernel_size, mask_id))
            & 0xFFFFFFFF
        )

    @classmethod
    def validate_inputs(cls, *args, **kwargs) -> bool:
        preserve_alpha = bool(kwargs.get("preserve_alpha", False))
        image = kwargs.get("image")
        # Only validate if image is already a PIL Image
        if (
            preserve_alpha
            and isinstance(image, Image.Image)
            and image.mode not in ("RGBA", "LA", "P")
        ):
            logger.warning(
                f"{cls.debug_header} Warning: preserve_alpha requested but source image has no alpha channel. "
                f"   Output will be generated as an opaque image."
            )
        return True

    @classmethod
    def execute(
        cls,
        image: torch.Tensor,
        mask: torch.Tensor | None = None,
        smooth: bool = True,
        sat_threshold: float = 0.08,
        kernel_size: int = 3,
        preserve_alpha: bool = True,
        invert_alpha: bool = False,
        **kwargs,
    ) -> io.NodeOutput:
        if kernel_size % 2 == 0:
            kernel_size += 1
            logger.warning(
                f"{cls.debug_header} kernel_size rounded up to {kernel_size} "
                f"(must be odd for a symmetric smoothing kernel)."
            )

        frames = []
        for rgb, alpha_f32 in color_frames(image, mask if preserve_alpha else None, preserve_alpha):
            if invert_alpha and alpha_f32 is not None:
                alpha_f32 = 1.0 - alpha_f32
            c_max = rgb.max(axis=-1)
            c_min = rgb.min(axis=-1)
            chroma = c_max - c_min  # absolute chroma

            neutral_mask = chroma < sat_threshold

            grey = rgb.mean(axis=-1)
            if smooth:
                grey = nd.uniform_filter(grey, size=kernel_size)
            rgb[neutral_mask] = grey[neutral_mask, None]
            frames.append(color_output(rgb, alpha_f32))
        return stack_frames(frames)


class LoadICCProfile(io.ComfyNode):
    """
    Loads an ICC color profile from the models/icc_profiles folder.
    """

    icc_folder = "icc_profiles"

    @classmethod
    def get_valid_icc_profiles(cls, color_profiles: list[str]) -> list[str]:
        if color_profiles is None or len(color_profiles) < 0:
            return []

        valid_profiles = []
        for cp in color_profiles:
            if cp.lower().endswith((".icc", ".icm")):
                try:
                    profile = ImageCms.getOpenProfile(
                        folder_paths.get_full_path(cls.icc_folder, cp)
                    )
                    if profile:
                        valid_profiles.append(cp)
                except (IOError, TypeError, Exception):
                    logger.warning(f"Skipping invalid profile: {cp}")

        return valid_profiles

    @staticmethod
    def get_icc_profile_info(profile: ImageCms.ImageCmsProfile) -> dict[str, str]:
        if profile and isinstance(profile, ImageCms.ImageCmsProfile):
            return {
                "model": profile.profile.model,
                "manufacturer": profile.profile.manufacturer,
                "description": profile.profile.profile_description,
                "copyright": profile.profile.copyright,
            }
        else:
            return {}

    @staticmethod
    def get_icc_profile_info_plain_text(profile: ImageCms.ImageCmsProfile) -> str:
        if profile and isinstance(profile, ImageCms.ImageCmsProfile):
            return f"""
                Model: {profile.profile.model}\n
                Manufacturer: {profile.profile.manufacturer}\n
                Description: {profile.profile.profile_description}\n
                Copyright: {profile.profile.copyright}
            """
        else:
            return "no data"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="LoadICCProfile",
            display_name="Load ICC Profile",
            category=define.author,
            inputs=[
                io.Combo.Input(
                    id="profile",
                    display_name="Profile",
                    options=cls.get_valid_icc_profiles(
                        folder_paths.get_filename_list(cls.icc_folder)
                    ),
                )
            ],
            outputs=[
                io.Custom("ICC_PROFILE").Output(
                    id="icc_profile", display_name="ICC_PROFILE"
                ),
                io.String.Output(id="icc_profile_info", display_name="ICC_INFO"),
            ],
        )

    @classmethod
    def execute(cls, profile: str, **kwargs) -> io.NodeOutput:
        path = folder_paths.get_full_path(cls.icc_folder, profile)
        if not path:
            raise FileNotFoundError(f"ICC profile {profile} not found.")
        with open(path, "rb") as f:
            icc_data = f.read()
        icc_info = ImageCms.getOpenProfile(path)
        return io.NodeOutput(icc_data, cls.get_icc_profile_info_plain_text(icc_info))


class SaveImageICO(io.ComfyNode):
    """
    Save multiple images to disk as a bundled ICO file.
    """

    output_dir = folder_paths.get_output_directory()
    prefix_append = ""

    debug_header = "[ComfyUI-SaveImageICO]"

    valid_ico_sizes = {16, 24, 32, 48, 64, 128, 256}
    max_images = 256

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="SaveImageICO",
            display_name="Save Image (ICO)",
            category=define.author,
            description="Save the image batch to disk as a single bundled ICO file.\nImages must be square and one of the standard ICO sizes\n(16, 24, 32, 48, 64, 128, 256).\nInvalid images are optionally saved as fallback PNGs.",
            inputs=[
                io.Image.Input(
                    id="images",
                    display_name="Images",
                    tooltip="The images to be bundled into a single ICO file.\nEach image must be square and match a valid ICO size\n(16, 24, 32, 48, 64, 128, or 256 px).",
                ),
                io.String.Input(
                    id="filename_prefix",
                    display_name="Filename Prefix",
                    tooltip="The prefix for the file to save. This may include formatting information such as %date:yyyy-MM-dd% or %Empty Latent Image.width% to include values from nodes.",
                    default=define.default_file_name,
                ),
                io.Boolean.Input(
                    id="save_invalid_as_png",
                    display_name="Save Invalid as PNG",
                    tooltip="When enabled, images that fail ICO validation are saved as\nindividual PNG files with an `_INVALID` suffix.\nWhen disabled, invalid images are silently discarded.",
                    default=True,
                ),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def is_valid_ico_frame(cls, img: Image.Image) -> bool:
        return img.width == img.height and img.width in cls.valid_ico_sizes

    @classmethod
    def execute(
        cls,
        images: torch.Tensor,
        filename_prefix: str = define.default_file_name,
        save_invalid_as_png: bool = True,
        **kwargs,
    ) -> io.NodeOutput:
        batch_size = images.shape[0]
        if batch_size > cls.max_images:
            raise ValueError(
                f"{cls.debug_header} Batch size {batch_size} exceeds the ICO limit of {cls.max_images} frames."
            )

        f_output_folder, filename, c, subfolder, filename_prefix = (
            ImageSaveHelperExt.get_save_image_path(
                filename_prefix, cls.output_dir, images[0].shape[1], images[0].shape[0]
            )
        )
        if not os.path.exists(f_output_folder):
            os.makedirs(f_output_folder)

        pil_images = ImageSaveHelperExt.to_pillow_images(images)

        valid_frames: list[Image.Image] = []
        invalid_frames: list[tuple[int, Image.Image]] = []
        for idx, img in enumerate(pil_images):
            img = img.convert("RGBA")
            if cls.is_valid_ico_frame(img):
                valid_frames.append(img)
            else:
                invalid_frames.append((idx, img))

        results = []

        if valid_frames:
            ico_file = f"{filename}_{c:05}_.ico"
            ico_path = os.path.join(f_output_folder, ico_file)
            valid_frames[0].save(
                ico_path,
                format="ICO",
                append_images=valid_frames[1:],
                sizes=[(img.width, img.height) for img in valid_frames],
            )
            results.append(ui.SavedResult(ico_file, subfolder, io.FolderType.output))
            c += 1

        if invalid_frames:
            if save_invalid_as_png:
                for idx, img in invalid_frames:
                    png_file = f"{filename}_{c:05}_INVALID.png"
                    img.save(os.path.join(f_output_folder, png_file))
                    results.append(
                        ui.SavedResult(png_file, subfolder, io.FolderType.output)
                    )
                    c += 1
            else:
                logger.warning(
                    f"{cls.debug_header} {len(invalid_frames)} image(s) failed ICO validation and were discarded "
                    f"(indices: {[i for i, _ in invalid_frames]}). "
                    f"Valid ICO frames must be square and one of: {sorted(cls.valid_ico_sizes)} px."
                )

        return io.NodeOutput(ui=ui.SavedImages(results))

class ICOPacker(io.ComfyNode):
    """
    Prepare the info to be packed into an ICO file.
    """

    valid_ico_sizes = frozenset({16, 24, 32, 48, 64, 128, 256})
    max_size_slots = len(valid_ico_sizes)
    image_input_prefix = "image_"
    mask_input_prefix = "mask_"

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="ICOPacker",
            display_name="ICO Packer",
            category=define.author,
            description="Pack multiple images into a single ICO file.\nUse the node menu to add image/mask pairs per ICO size.",
            inputs=[
                io.Boolean.Input(
                    id="crop_images",
                    display_name="Crop Images",
                    tooltip="When enabled, images (and masks) larger than the slot size are cropped to that size before packing.",
                    default=False,
                ),
                io.Combo.Input(
                    id="crop_reference_point",
                    display_name="Reference Point",
                    tooltip="When Crop Images is enabled, choose the anchor for the crop window.",
                    options=["center", "top-left"],
                    default="center",
                ),
            ],
            outputs=[
                io.Custom("ICO_PACKER").Output(
                    id="ico_packer",
                )
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            accept_all_inputs=True,
        )

    @classmethod
    def _size_from_input_id(cls, prefix: str, input_id: str) -> int | None:
        if not input_id.startswith(prefix):
            return None
        try:
            size = int(input_id[len(prefix):])
        except ValueError:
            return None
        return size if size in cls.valid_ico_sizes else None

    @staticmethod
    def _crop_window_origin(h: int, w: int, size: int, reference: str) -> tuple[int, int]:
        if reference == "top-left":
            return 0, 0
        return max(0, (h - size) // 2), max(0, (w - size) // 2)

    @classmethod
    def _crop_image_to_size(
        cls,
        tensor: torch.Tensor,
        size: int,
        reference: str,
    ) -> torch.Tensor:
        if tensor.ndim != 4:
            return tensor
        _, h, w, _ = tensor.shape
        if h == size and w == size:
            return tensor
        if h < size or w < size:
            return tensor
        y, x = cls._crop_window_origin(h, w, size, reference)
        return tensor[:, y:y + size, x:x + size, :].contiguous()

    @classmethod
    def _crop_mask_to_size(
        cls,
        tensor: torch.Tensor,
        size: int,
        reference: str,
    ) -> torch.Tensor:
        if tensor.ndim == 2:
            tensor = tensor.unsqueeze(0)
        if tensor.ndim != 3:
            return tensor
        _, h, w = tensor.shape
        if h == size and w == size:
            return tensor
        if h < size or w < size:
            return tensor
        y, x = cls._crop_window_origin(h, w, size, reference)
        return tensor[:, y:y + size, x:x + size].contiguous()

    @classmethod
    def execute(
        cls,
        crop_images: bool = False,
        crop_reference_point: str = "center",
        **kwargs,
    ) -> io.NodeOutput:
        images: dict[int, torch.Tensor] = {}
        masks: dict[int, torch.Tensor] = {}
        reference = crop_reference_point if crop_reference_point in ("center", "top-left") else "center"
        for key, value in kwargs.items():
            if value is None:
                continue
            if key.startswith(cls.image_input_prefix):
                size = cls._size_from_input_id(cls.image_input_prefix, key)
                if size is not None:
                    if crop_images:
                        value = cls._crop_image_to_size(value, size, reference)
                    images[size] = value
            elif key.startswith(cls.mask_input_prefix):
                size = cls._size_from_input_id(cls.mask_input_prefix, key)
                if size is not None:
                    if crop_images:
                        value = cls._crop_mask_to_size(value, size, reference)
                    masks[size] = value
        payload = {
            "sizes": sorted(images.keys()),
            "images": images,
            "masks": masks,
        }
        return io.NodeOutput(payload)

class SaveImageAdvancedICO(io.ComfyNode):
    """
    Save multiple images to disk as a bundled ICO file with explicit size choices.
    """

    output_dir = folder_paths.get_output_directory()
    prefix_append = ""

    debug_header = "[ComfyUI-SaveImageAdvancedICO]"

    max_images = 256

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="SaveImageAdvancedICO",
            display_name="Save Image Advanced (ICO)",
            category=define.author,
            description="Save images from an ICO Packer node to disk as a single bundled ICO file.\nEach packed size must match its image dimensions (e.g. 32×32 for size 32).\nInvalid images are optionally saved as fallback PNGs.",
            inputs=[
                io.Custom("ICO_PACKER").Input(
                    id="ico_packer",
                    display_name="ICO Packer",
                    tooltip="Connect an ICO Packer node output.\nContains per-size images and optional masks.",
                ),
                io.Combo.Input(
                    id="color_depth",
                    display_name="Color Depth",
                    tooltip="The color depth of the images.",
                    options=["8bit", "16bit", "32bit"],
                    default="8bit",
                ),
                io.Combo.Input(
                    id="compression",
                    display_name="Compression",
                    tooltip="The compression of the images.",
                    options=["none", "RLE", "ZIP"],
                    default="none",
                ),
                io.Boolean.Input(
                    id="join_alpha",
                    display_name="Join Alpha Channel",
                    tooltip="Whether to join the alpha channel of the images.",
                    default=False,
                ),
                io.Boolean.Input(
                    id="invert_alpha",
                    display_name="Invert Alpha",
                    tooltip="Whether to invert the alpha channel of the images.",
                    default=False,
                ),
                io.String.Input(
                    id="filename_prefix",
                    display_name="Filename Prefix",
                    tooltip="The prefix for the file to save. This may include formatting information such as %date:yyyy-MM-dd% or %Empty Latent Image.width% to include values from nodes.",
                    default=define.default_file_name,
                ),
                io.Boolean.Input(
                    id="save_to_input_folder",
                    display_name="Save to Input Folder",
                    tooltip="Whether to sync the image to the input folder.",
                    default=False,
                ),
                io.Boolean.Input(
                    id="sort_by_size",
                    display_name="Sort by Size",
                    tooltip="When enabled, the images will be sorted by size before being bundled into the ICO file.",
                    default=False,
                ),
                io.Boolean.Input(
                    id="save_invalid_as_png",
                    display_name="Save Invalid as PNG",
                    tooltip="When enabled, images that fail ICO validation are saved as\nindividual PNG files with an `_INVALID` suffix.\nWhen disabled, invalid images are silently discarded.",
                    default=True,
                ),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def _unpack_ico_packer(cls, ico_packer: dict | None) -> tuple[dict[int, torch.Tensor], dict[int, torch.Tensor], list[int]]:
        if not ico_packer or not isinstance(ico_packer, dict):
            raise ValueError(f"{cls.debug_header} ICO Packer input is required.")
        raw_images = ico_packer.get("images") or {}
        raw_masks = ico_packer.get("masks") or {}
        if not raw_images:
            raise ValueError(f"{cls.debug_header} ICO Packer has no images.")
        input_tensors: dict[int, torch.Tensor] = {
            int(size): tensor for size, tensor in raw_images.items() if tensor is not None
        }
        input_masks: dict[int, torch.Tensor] = {
            int(size): mask for size, mask in raw_masks.items() if mask is not None
        }
        packer_sizes = ico_packer.get("sizes")
        if isinstance(packer_sizes, list) and packer_sizes:
            size_order = [int(s) for s in packer_sizes if int(s) in input_tensors]
        else:
            size_order = []
        for size in sorted(input_tensors):
            if size not in size_order:
                size_order.append(size)
        return input_tensors, input_masks, size_order

    @classmethod
    def execute(
        cls,
        ico_packer: dict,
        color_depth: str = "8bit",
        compression: str = "none",
        join_alpha: bool = False,
        invert_alpha: bool = False,
        filename_prefix: str = define.default_file_name,
        save_to_input_folder: bool = False,
        sort_by_size: bool = False,
        save_invalid_as_png: bool = True,
        **kwargs,
    ) -> io.NodeOutput:
        input_tensors, input_masks, size_order = cls._unpack_ico_packer(ico_packer)

        if not input_tensors:
            raise ValueError(f"{cls.debug_header} No images provided to any size slot.")

        ref_size = min(input_tensors)
        ref_tensor = input_tensors[ref_size]
        f_output_folder, filename, c, subfolder, filename_prefix = (
            ImageSaveHelperExt.get_save_image_path(
                filename_prefix, cls.output_dir,
                ref_tensor.shape[2], ref_tensor.shape[1],
            )
        )
        f_input_folder = os.path.join(folder_paths.get_input_directory(), subfolder)
        os.makedirs(f_output_folder, exist_ok=True)

        # Resolve target color mode.
        # join_alpha / 32bit → RGBA; 16bit → RGB; 8bit → P (256-color palette).
        if join_alpha or color_depth == "32bit":
            target_mode = "RGBA"
        elif color_depth == "8bit":
            target_mode = "P"
        else:
            target_mode = "RGB"

        valid_frames: list[tuple[int, Image.Image]] = []
        invalid_frames: list[tuple[int, Image.Image]] = []

        ordered_sizes = sorted(input_tensors) if sort_by_size else size_order
        for expected_size in ordered_sizes:
            img = ImageSaveHelperExt.to_pillow_image(input_tensors[expected_size], 0)

            img = img.convert("RGBA")

            if join_alpha:
                mask_tensor = input_masks.get(expected_size)
                if mask_tensor is not None:
                    m = mask_tensor[0] if mask_tensor.ndim == 3 else mask_tensor
                    if invert_alpha:
                        m = 1.0 - m
                    m_np = (m.cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
                    m_pil = Image.fromarray(m_np, mode="L")
                    if m_pil.size != (img.width, img.height):
                        m_pil = m_pil.resize((img.width, img.height), Image.LANCZOS)
                    img.putalpha(m_pil)
                elif invert_alpha:
                    r, g, b, a = img.split()
                    a = a.point(lambda x: 255 - x)
                    img = Image.merge("RGBA", (r, g, b, a))

            img = img.convert(target_mode)

            if img.width == expected_size and img.height == expected_size:
                valid_frames.append((expected_size, img))
            else:
                invalid_frames.append((expected_size, img))

        results = []

        if valid_frames:
            pil_frames = [img for _, img in valid_frames]
            sizes = [(img.width, img.height) for img in pil_frames]
            ico_file = f"{filename}_{c:05}_.ico"
            ico_path = os.path.join(f_output_folder, ico_file)

            save_kwargs: dict = {"sizes": sizes}
            if compression == "ZIP":
                # PNG-compressed frames (Windows Vista+ / Pillow extension)
                save_kwargs["bitmap_format"] = "png"

            pil_frames[0].save(
                ico_path,
                format="ICO",
                append_images=pil_frames[1:],
                **save_kwargs,
            )
            results.append(ui.SavedResult(ico_file, subfolder, io.FolderType.output))

            if save_to_input_folder:
                os.makedirs(f_input_folder, exist_ok=True)
                target = os.path.join(f_input_folder, ico_file)
                if os.path.exists(target):
                    target = os.path.join(
                        f_input_folder,
                        f"{filename}_{c:05}_{int(time.time())}.ico",
                    )
                pil_frames[0].save(
                    target, format="ICO", append_images=pil_frames[1:], **save_kwargs
                )

            c += 1

        if invalid_frames:
            if save_invalid_as_png:
                for expected_size, img in invalid_frames:
                    png_file = f"{filename}_{c:05}_INVALID.png"
                    png_img = img.convert("RGBA") if img.mode == "P" else img
                    png_img.save(os.path.join(f_output_folder, png_file))
                    results.append(ui.SavedResult(png_file, subfolder, io.FolderType.output))
                    c += 1
            else:
                logger.warning(
                    f"{cls.debug_header} {len(invalid_frames)} image(s) failed ICO size validation "
                    f"and were discarded (expected sizes: {[s for s, _ in invalid_frames]}). "
                    f"Each slot only accepts an image whose dimensions exactly match its label."
                )

        return io.NodeOutput(ui=ui.SavedImages(results))
