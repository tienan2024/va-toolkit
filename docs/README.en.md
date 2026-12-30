<p align="center">
  <img src="../.github/images/va-toolkit.svg" width="100%" alt="VA Toolkit · Vision &amp; Automation">
</p>

<p align="center">
  <a href="https://github.com/tienan2024/va-toolkit/releases/latest"><img alt="GitHub Release" src="https://img.shields.io/github/v/release/tienan2024/va-toolkit?label=VA%20Toolkit&amp;color=ed712f"></a>
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-2479bc">
  <a href="../packaging/requirements.txt"><img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3976a4"></a>
  <a href="../packaging/requirements.txt"><img alt="Qt for Python · PySide6" src="https://img.shields.io/badge/Qt-PySide6-008774"></a>
</p>

<p align="center">
  <strong>A Windows desktop toolkit for machine vision engineers</strong><br>
  <a href="https://8.136.193.85:8443/s/787wkdv6/">Website</a> ·
  <a href="https://github.com/tienan2024/va-toolkit/releases/latest">Download</a> ·
  <a href="00-索引.md">Documentation (Chinese)</a> ·
  <a href="https://github.com/tienan2024/va-toolkit/issues">Issues</a> ·
  <a href="../README.md">简体中文</a>
</p>

**VA Toolkit** (formerly VT STUDIO) brings seven tools into one workspace. Plan camera placement, prepare inspection images, test VisionMaster scripts and check the parts list before a machine ships. The desktop interface is primarily in Chinese.

## 🚀 Quick start

1. Download the **[Windows x64 portable ZIP](https://8.136.193.85:8443/updates/va-toolkit/stable/8.5.1/VAToolkit-8.5.1-windows-x64.zip)** or pick the file starting with `VAToolkit-` from [GitHub Releases](https://github.com/tienan2024/va-toolkit/releases/latest).
2. Extract the entire archive and run `VTStudioToolbox\VAToolkit.exe`. Keep the `_internal` folder alongside it. The portable build includes Python.
3. Open **工位示意图** (station layout), select **轴测图** (isometric view) and click a light. Edit the angle or distance along its optical axis. Install the station model library in Settings and load CV1 to try this workflow.

> The optional model library is available under **系统设置 → 工位模型库**. Ask your administrator for a download code for the first installation. Installed models work offline.

Users on 8.2.2 or earlier need a one-time manual upgrade to the new signed channel. Version 8.5.1 adds five splice shapes, adjustable darkness and ROI-based length to the optional [GPU defect generator](AI胶滴生成.md). The same 1.1.0 module remains compatible. The optional monochrome LoRA workflow requires a separate local runtime and weights.

## 🧰 Design and commissioning

| [Camera parameters](13-相机参数.md) | [VisionMaster scripts](10-脚本生成与测试.md) |
| :--- | :--- |
| [![Camera settings and image dimensions](../.github/images/camera.png)](../.github/images/camera.png) | [![Signal mapping and C# preview](../.github/images/script.png)](../.github/images/script.png) |
| Calculate field of view, pixel scale and line trigger ratios. Compare a preset with camera readback before confirming a write. | Map AI labels and independent signals to ordered defect flags. Test the generated C# before applying changes to a copy of a SOL project. |

| [Station layout](20-工位示意图.md) | [Packing list](18-发货清单.md) |
| :--- | :--- |
| [![Camera and lights aimed at the inspection surface](../.github/images/station.png)](../.github/images/station.png) | [![Cabinet, PLC and station connections](../.github/images/shipping.png)](../.github/images/shipping.png) |
| Place cameras, lights and mounts around a shared target. Export a PNG or use SolidWorks to generate assemblies, drawings and DWG files. | Connect stations to industrial PCs and the machine PLC, exclude parts already on site and export an Excel packing list. |

## 🔍 Images and annotation

- **[Image size and origin](使用说明.md#尺寸与原点)** — Crop or pad images in batches and update VisionTrain annotation paths and indexes.
- **[Defect synthesis](06-多NG素材池.md)** — Select a real defect, mark allowed placement areas and generate training samples with matching [VT polygon XML](09-VT_XML导出.md) and masks.
- **[Tablet annotation](19-平板标注.md)** — Use an Android stylus and USB shortcuts on Windows. The tablet workflow uses spacedesk for the display.

| Example input | Synthetic defect | Changed pixels |
| :---: | :---: | :---: |
| ![Clean sample](../website/vt-studio/demo-ok.jpg) | ![Synthetic stain](../website/vt-studio/demo-ng.jpg) | ![Change mask](../website/vt-studio/demo-mask.png) |

Keep test images independent of their training counterparts. Evaluate final performance on real production samples.

## 🤖 Scripting and automation

The assistant can propose rule changes, show the generated C# diff and run offline tests. Review the result before applying it. Natural-language requests require a signed-in local Codex installation and send the request and relevant rules to the model service. You can also [import an offline plan](10-脚本生成与测试.md) or use the [CLI](04-AI命令行接口.md).

Hardware access requires the MVS SDK. Applying a script to a SOL copy requires a compatible VisionMaster installation and SDK. Native CAD exports require SolidWorks and the relevant part files.

<details>
<summary><strong>Run from source</strong></summary>

Use Python 3.10 or later on Windows. Run these commands in the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.\.venv\Scripts\python.exe src/app.py
```

[Build instructions](使用说明.md#开发与打包) · [Data formats](01-实现与数据格式.md) · [Verification notes](02-验证记录.md)

</details>

## 💬 Feedback and contributions

[Open an issue](https://github.com/tienan2024/va-toolkit/issues) with the version, steps, expected result and observed behavior. Remove credentials, customer details, production images and model access codes before sharing. For code changes, update the relevant documentation and describe what you tested.
