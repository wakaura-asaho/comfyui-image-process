# ComfyUI Image Process

A collection of image-processing nodes designed to enhance and refine AI-generated images within ComfyUI workflows.

<p align="center">
<img src="https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/logo.png" alt="Logo" style="display: block; margin: 0 auto; text-align: center;">
</p>

## Nodes Included

### 1. Achromatic Stabilizer

Removes color casts from near-neutral areas. Smoothing averages brightness while keeping corrected pixels grey.

* **Saturation Threshold:** Selects pixels whose highest and lowest RGB channels differ by less than this value. Default is `0.08`.
* **Smooth Transitions:** Averages brightness in corrected areas with **Smoothing Kernel Size**.
* **Preserve Alpha:** Uses a supplied mask or the image's own alpha channel.
* **Invert Alpha:** Inverts the alpha channel before output.
* **Dual Output:** Returns both `OUTPUT` and `ALPHA`.

### 2. Chroma Stabilizer

Reduces color noise before upscaling by filtering the two chroma channels while retaining luma.

* **Diameter:** Bilateral filter window. Default is `7`.
* **Sigma Color** and **Sigma Space:** Control how strongly nearby chroma values are blended.

### 3. Color Patch Flatten

Moves selected HSV channels toward the patch mean within a tolerance. A mask selects the reference pixels for the mean.

* **HSV Control:** Independently toggles flattening for Hue (`H`), Saturation (`S`) and Brightness (`V`).
* **Flatten Tolerance:** Larger values weaken the effect.
* **Alpha Mask:** Restricts the region used for the mean and the flattening.

### 4. Color Patch Merge

Groups similar colors and replaces them with their local averages.

* **Smooth:** Edge-preserving bilateral filtering, controlled by `Neighborhood`.
* **Unify:** Groups similar colors in RGB or Lab, controlled by `Iterations` and `Minimal Area`.
* **Use Lab Colors:** Converts RGB to Lab for perceptually closer grouping when **Unify** is selected.

### 5. Load ICC Profile

Loads an ICC color profile from `ComfyUI/models/icc_profiles`.

* **Profile Selection:** Choose valid `.icc` or `.icm` files.
* **ICC_PROFILE:** Profile data for **Save Image Advanced (Wakaura)**.
* **ICC_INFO:** Model, manufacturer, description and copyright information.

![Connecting Load ICC Profile to TIFF export](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/save_image_icc.png)

> [!NOTE]
> Choose a profile matching the image's color space. Embedding a profile does not convert pixels between color spaces.

> [!WARNING]
> `BMP` and `TGA` skip ICC embedding.

### 6. Save Image Advanced (Wakaura)

Saves images in PNG, JPG, WebP, TIFF, BMP, TGA or AVIF. The node ID is `SaveImageAdvancedCustom`. ComfyUI's native DynamicCombo shows controls for the selected format.

![Wakaura saver on the left and ComfyUI’s built-in saver on the right](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/node_diff_save_image_adv.png)

Connect **Images**, set **Filename Prefix** and choose **Format**. The controls change with the format.

| Format | Format controls | Alpha mask | Workflow metadata |
| --- | --- | --- | --- |
| PNG | Compression level 0–9, DPI | Yes | PNG text |
| JPG | Quality 1–100, DPI | No | EXIF |
| WebP | Lossy quality 1–100 | Yes | EXIF |
| TIFF | Compression, DPI | Yes, except bilevel CCITT | Image description |
| BMP | 24-bit or 32-bit, DPI | 32-bit only | No |
| TGA | RLE compression | Yes | No |
| AVIF | Quality 0–100, speed 0–10, DPI setting | Yes | No |

![The same saver configured for JPG, BMP and AVIF](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/save_image_simple.png)

* **Disable Metadata:** Defaults to on. Turn it off to embed prompt and workflow information in supported formats.
* **Join Alpha Channel:** Applies the connected mask. White is opaque and black is transparent. Enable **Invert Alpha** for the opposite convention. Without a mask, the saver skips the mask operation. A short mask batch reuses its last mask.
* **Save To Input Folder:** Copies the encoded file into the matching input subfolder. A name collision creates a unique copy with the original extension.
* **Filename Prefix Tokens:** Use `%date:FORMAT%`, `%year%`, `%month%`, `%width%`, `%batch_num%` and related tokens. Right-click the node for **Insert Filename Token**.

> [!NOTE]
> The similarly named **Save Image (Advanced)** under **image** belongs to ComfyUI.

> [!WARNING]
> ComfyUI may not display TIFF or TGA files in the preview pane. The preview is a PNG copy; the saved file uses the chosen format. Some readers ignore 32-bit BMP alpha or DPI metadata. CCITT produces a black-and-white TIFF.

### 7. Deprecated Format Savers

The five basic and five advanced JPG, BMP, TIFF, TGA and AVIF savers remain registered as deprecated nodes. Existing graphs retain their controls and defaults. For new graphs, choose **Save Image Advanced (Wakaura)**.

> [!NOTE]
> The browser recognizes the older flat widget layouts of `SaveImageAdvancedCustom` and the pack's earlier `SaveImageAdvanced` and loads them through `SaveImageAdvancedLegacy`. The built-in ComfyUI node keeps its own ID. For old API prompts using the colliding `SaveImageAdvanced` ID, change the custom saver ID to `SaveImageAdvancedCustom`.
> Flat API settings remain supported. New API prompts use the format name and dotted input keys, for example `"format": "avif"`, `"format.quality": 80` and `"format.speed": 6`.

### 8. Save Image (ICO)

Saves an image batch as a Windows `.ico` file.

* **Batch Input:** Each frame is checked against valid ICO sizes (16, 24, 32, 48, 64, 128, 256 px square).
* **Save Invalid as PNG:** Writes mismatched frames as `_INVALID.png` files. When disabled, invalid frames are discarded.

### 9. ICO Packer

Collects image and optional mask inputs by size, from 16 to 256 pixels.

* **Dynamic Inputs:** Right-click for **Add Input**, **Batch Add Input** or **Remove Input**.
* **Crop Images:** Crops oversized images and masks together from the center or top left.
* **Output:** `ICO_PACKER` for **Save Image Advanced (ICO)**.

### 10. Save Image Advanced (ICO)

Accepts the packer output and writes a bundled `.ico` file.

* **Color Depth:** `8bit`, `16bit` or `32bit`.
* **Compression:** `none`, `RLE` or `ZIP`.
* **Join Alpha Channel / Invert Alpha:** Applies the packed mask as the alpha channel.
* **Sort by Size:** Reorders frames from smallest to largest before bundling.
* **Save to Input Folder:** Copies the `.ico` into the input folder.
* **Save Invalid as PNG:** Writes size-mismatched frames as fallback PNGs.

![ICO Packer and advanced ICO export](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/save_image_ico.png)

---

## Example Usage

The `Achromatic Stabilizer` is useful for removing color casts from near-white or near-black regions. Start with **Saturation Threshold** at `0.08`. Raising it includes more pixels based on the difference between their highest and lowest RGB channels. **Preserve Alpha** uses a supplied mask or the image's own alpha channel.

![Achromatic Stabilizer connected to the unified saver](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/example.png)

To use the node:

1. Connect to **Image**.
2. (Optional) Connect an **Alpha Mask**.
3. Adjust **Saturation Threshold**.
4. Enable **Smooth Transitions** to blend corrected areas.
5. Set **Smoothing Kernel Size** for blending intensity.
6. Toggle **Preserve Alpha** as needed.

The `Save Image Advanced (Wakaura)` node can finalize the workflow with an alpha channel.

![PNG export with a connected alpha mask](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/save_image_adv.png)

[Open the alpha example](workflows/example_workflow_imagesv.json) to export a blue square with 60% opacity. Replace **Empty Image** and **Create Solid Mask** with your own sources. Leave **Disable Metadata** on to reduce file size.

Right-click a saver and choose **Insert Filename Token**. For example, `renders/%date:yyyy-MM-dd%/%hour%-%minute%_%width%x%height%_%batch_num%` groups images by date and includes the time, dimensions and batch index. Individual date and time tokens include `%year%`, `%month%`, `%day%`, `%hour%`, `%minute%` and `%second%`.

![Insert Filename Token menu](https://github.com/wakaura-asaho/comfyui-image-process/blob/main/docs/filename_token.png)

[Open the ICO example](workflows/example_workflow_imagesv_ico.json) and select your source image.

Example workflows in the `workflows` folder:

| File | Description |
|------|-------------|
| `example_workflow.json` | Achromatic Stabilizer with the unified saver |
| `example_workflow_imagesv.json` | PNG export with a connected alpha mask |
| `example_workflow_imagesv_ico.json` | ICO Packer and advanced ICO export |

---

## Installation

Version **1.4.0** uses ComfyUI's V3 API and native DynamicCombo. Tested with ComfyUI **0.48.0** and frontend **1.61.17**. ComfyUI manages the frontend and the device-specific PyTorch installation. See [compatible versions and notices](#compatible-versions-and-notices).

### Method 1: ComfyUI Manager (Recommended)

1. Install [ComfyUI-Manager](https://github.com/ltdrdata/ComfyUI-Manager).
2. Click on **"Install via Git URL"**.
3. Paste the URL of this repository.
4. Restart ComfyUI.

### Method 2: Manual Installation

1. Open a terminal in your `ComfyUI/custom_nodes` folder.
2. Clone this repository:

```bash
git clone https://github.com/wakaura-asaho/comfyui-image-process.git
```

3. Install dependencies with ComfyUI's Python environment:

```bash
python -m pip install -r comfyui-image-process/requirements.txt --upgrade-strategy only-if-needed
```

4. Restart ComfyUI and refresh your browser.

> [!WARNING]
> **Dependency Notice:** Use `--upgrade-strategy only-if-needed` to avoid unnecessary version conflicts.

---

## File Structure

To keep the logic and UI clean, this extension uses:

* `image_process.py`: Backend logic and node definitions for color tools, ICC loading and ICO export.
* `savers.py`: Unified saver, DynamicCombo format controls and deprecated format savers.
* `image_helper.py`: Shared save helpers, including the filename prefix resolver.
* `define.py`: Shared category, logger name and default save values.
* `web/image_process.js`: Frontend extensions (widget visibility, ICO packer inputs, filename token menu, legacy saver layouts).
* `workflows/`: Example workflows.
* `docs/`: Screenshots referenced in this README.

## Usage Tips

> [!TIP]
> **Saturation Threshold:** Start at `0.08`. Use lower values (for example `0.05`) for more aggressive correction, or higher values (for example `0.15`) to be conservative.

> [!TIP]
> **Smoothing Kernel Size:** Use 3–5 for subtle corrections. Try 7–15 for stronger smoothing, though it may blur regions.

> [!TIP]
> **Alpha Preservation:** Enable **Preserve Alpha** with an optional mask to maintain transparency.

> [!TIP]
> **Filename tokens:** Right-click any save node and choose **Insert Filename Token** to append a token without typing. Combine tokens freely, for example `renders/%date:yyyy-MM-dd%/%hour%-%minute%`.

> [!TIP]
> **TIFF compression:** `tiff_ccitt` is for black-and-white documents or line art. For photography, use `tiff_lzw`, `tiff_deflate` or `tiff_adobe_deflate`.

## Compatible Versions and Notices

This pack uses the ComfyUI V3 extension API (`ComfyExtension`). Version **1.4.0** uses native DynamicCombo for the unified saver.

* Tested Environment: ComfyUI 0.48.0, frontend 1.61.17.
* Dependencies: NumPy >= 2.3.5, Pillow >= 12.1.0, SciPy >= 1.16.3, OpenCV >= 4.13.0.92, scikit-image >= 0.26.0, piexif >= 1.1.3.

### Version 1.4.0

* **One saver for seven formats.** Save Image Advanced (Wakaura) replaces the earlier format-specific savers. DynamicCombo shows controls for the selected format, including BMP bit depth and AVIF encoding speed.
* **Existing workflows still load.** The ten format-specific savers remain available as deprecated nodes. The browser recognizes older Wakaura saver layouts without changing ComfyUI's built-in saver.
* **More reliable exports.** Joining alpha without a mask no longer causes an error. Input-folder copies keep their original file extension when names collide.
* **Color processing fixes.** Achromatic Stabilizer keeps corrected pixels grey when smoothing is enabled. The color tools now share mask resizing, normalization and output handling.
* **New node:** Chroma Stabilizer.

### Earlier releases

* Pack version: 1.2.0 (filename prefix tokens, ICO savers, `SaveImageAdvancedCustom` node ID).
* Pack version: 1.3.0 (ICO Packer, dynamic size slots).
