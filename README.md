# ComfyUI Image Process

![ComfyUI Image Process](docs/logo.png)

Nine nodes in the **Wakaura** category for color correction, image export and Windows icons.

## What's New in v1.4.0

- **One saver for seven formats.** Save Image Advanced (Wakaura) replaces 11 savers. ComfyUI's native DynamicCombo shows controls for the selected format, including BMP bit depth and AVIF encoding speed.
- **Existing workflows still load.** The ten format-specific savers remain available as deprecated nodes. The browser recognizes older Wakaura saver layouts without changing ComfyUI's built-in saver. [See the API migration note](#existing-workflows-and-api-prompts) for prompts using the old `SaveImageAdvanced` ID.
- **More reliable exports.** Joining alpha without a mask no longer causes an error. Input-folder copies keep their original file extension when names collide.
- **Color processing fixes.** Achromatic Stabilizer keeps corrected pixels grey when smoothing is enabled. The color tools now share mask resizing, normalization and output handling.
- **Installation and examples.** Updated dependency declarations, two example workflows and five screenshots.

## Installation

In ComfyUI Manager, install this repository by URL. For a manual installation, run these commands from `ComfyUI/custom_nodes` using ComfyUI's Python environment.

```sh
git clone https://github.com/wakaura-asaho/comfyui-image-process.git
python -m pip install -r comfyui-image-process/requirements.txt --upgrade-strategy only-if-needed
```

Restart ComfyUI and refresh your browser. The pack uses ComfyUI's V3 API and native DynamicCombo. Tested with ComfyUI 0.48.0 and frontend 1.61.17. ComfyUI manages the frontend and the device-specific PyTorch installation.

## Save Image Advanced (Wakaura)

Choose **Save Image Advanced (Wakaura)** under **Wakaura**. Its node ID is `SaveImageAdvancedCustom`. The similarly named **Save Image (Advanced)** under **image** belongs to ComfyUI.

![Wakaura saver on the left and ComfyUI’s built-in saver on the right](docs/node_diff_save_image_adv.png)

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

![The same saver configured for JPG, BMP and AVIF](docs/save_image_simple.png)

- **Disable Metadata** defaults to on. Turn it off to embed prompt and workflow information in supported formats.
- **Join Alpha Channel** applies the connected mask. White is opaque and black is transparent. Enable **Invert Alpha** for the opposite convention. Without a mask, the saver skips the mask operation. A short mask batch reuses its last mask.
- **Save To Input Folder** copies the encoded file into the matching input subfolder. A name collision creates a unique copy with the original extension.
- TIFF and TGA use temporary PNG previews. Some readers ignore 32-bit BMP alpha or DPI metadata. CCITT produces a black-and-white TIFF.

[Open the alpha example](workflows/example_workflow_imagesv.json) to export a blue square with 60% opacity. Replace **Empty Image** and **Create Solid Mask** with your own sources.

![PNG export with a connected alpha mask](docs/save_image_adv.png)

### Filename tokens

Right-click a saver and choose **Insert Filename Token**. For example, `renders/%date:yyyy-MM-dd%/%hour%-%minute%_%width%x%height%_%batch_num%` groups images by date and includes the time, dimensions and batch index. Individual date and time tokens include `%year%`, `%month%`, `%day%`, `%hour%`, `%minute%` and `%second%`.

![Insert Filename Token menu](docs/filename_token.png)

### Load ICC Profile

Put valid `.icc` or `.icm` files in `ComfyUI/models/icc_profiles`. Connect **ICC_PROFILE** to the saver. **ICC_INFO** provides model, manufacturer, description and copyright information.

Choose a profile matching the image's color space. Embedding a profile does not convert pixels between color spaces. BMP and TGA skip ICC embedding.

![Connecting Load ICC Profile to TIFF export](docs/save_image_icc.png)

### Existing workflows and API prompts

The five basic and five advanced JPG, BMP, TIFF, TGA and AVIF savers remain registered as deprecated nodes. Existing graphs retain their controls and defaults. For new graphs, choose the unified saver.

The browser recognizes the older flat widget layouts of `SaveImageAdvancedCustom` and the pack's earlier `SaveImageAdvanced` and loads them through `SaveImageAdvancedLegacy`. The built-in ComfyUI node keeps its own ID. For old API prompts using the colliding `SaveImageAdvanced` ID, change the custom saver ID to `SaveImageAdvancedCustom`.

Flat API settings remain supported. New API prompts use the format name and dotted input keys, for example `"format": "avif"`, `"format.quality": 80` and `"format.speed": 6`.

## Color tools

| Node | Use |
| --- | --- |
| Achromatic Stabilizer | Remove color casts from near-neutral areas. Smoothing averages brightness while keeping corrected pixels grey. |
| Chroma Stabilizer | Reduce color noise before upscaling by filtering the two chroma channels while retaining luma. |
| Color Patch Flatten | Move selected HSV channels toward the patch mean within a tolerance. A mask selects the reference pixels for the mean. |
| Color Patch Merge | Use **Smooth** for edge-preserving bilateral filtering or **Unify** to group similar colors in RGB or Lab. |

[Open the neutral-color example](workflows/example_workflow.json) and run it. The slightly tinted input becomes grey. Start with **Saturation Threshold** at 0.08. Raising it includes more pixels based on the difference between their highest and lowest RGB channels. **Preserve Alpha** uses a supplied mask or the image's own alpha channel.

![Achromatic Stabilizer connected to the unified saver](docs/example.png)

## ICO export

- **Save Image (ICO)** accepts an image batch directly.
- **ICO Packer** collects image and optional mask inputs by size, from 16 to 256 pixels. Right-click for **Add Input**, **Batch Add Input** or **Remove Input**. Enable **Crop Images** to crop oversized images and masks together from the center or top left.
- **Save Image Advanced (ICO)** accepts the packer output and controls color depth, compression, alpha, size ordering and PNG fallback for invalid frames.

[Open the ICO example](workflows/example_workflow_imagesv_ico.json) and select your source image.

![ICO Packer and advanced ICO export](docs/save_image_ico.png)

