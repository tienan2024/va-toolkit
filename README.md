<p align="center">
  <img src=".github/images/va-toolkit.svg" width="100%" alt="VA Toolkit · Vision &amp; Automation">
</p>

<p align="center">
  <a href="https://github.com/tienan2024/va-toolkit/releases/latest"><img alt="GitHub Release" src="https://img.shields.io/github/v/release/tienan2024/va-toolkit?label=VA%20Toolkit&amp;color=ed712f"></a>
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-2479bc">
  <a href="packaging/requirements.txt"><img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3976a4"></a>
  <a href="packaging/requirements.txt"><img alt="Qt for Python · PySide6" src="https://img.shields.io/badge/Qt-PySide6-008774"></a>
</p>

<p align="center">
  <strong>面向机器视觉工程师的 Windows 桌面工具箱</strong><br>
  <a href="https://8.136.193.85:8443/s/787wkdv6/">项目官网</a> ·
  <a href="https://github.com/tienan2024/va-toolkit/releases/latest">下载便携版</a> ·
  <a href="docs/使用说明.md">使用手册</a> ·
  <a href="docs/00-索引.md">技术文档</a> ·
  <a href="https://github.com/tienan2024/va-toolkit/issues">问题反馈</a> ·
  <a href="docs/README.en.md">English</a>
</p>

**VA Toolkit**（原 VT STUDIO）把七个常用工具放进同一个窗口。设计工位时，先算视野，再摆相机和光源。现场调试时，核对相机参数和 NG 判定。设备发货前，按工位连接关系检查配件并生成清单。

## 🚀 快速上手

1. 下载 **[Windows x64 便携版](https://8.136.193.85:8443/updates/va-toolkit/stable/8.5.1/VAToolkit-8.5.1-windows-x64.zip)**，也可以从 [GitHub Releases](https://github.com/tienan2024/va-toolkit/releases/latest) 选择以 `VAToolkit-` 开头的 ZIP。
2. 完整解压，双击 `VTStudioToolbox\VAToolkit.exe`。保留同目录的 `_internal`，无需另外安装 Python。
3. 打开 **工位示意图**，切换到「轴测图」，选中一盏条光，直接点击光轴旁的角度或距离修改数值。可先从「系统设置」安装工位模型库，再载入 CV1 体验。

> **[8.5.1 新功能](docs/8.5.1.md)**　[独立 GPU 模块](docs/AI胶滴生成.md) 支持五种接头形态，可调黑度并按选区自动取长。已有 1.1.0 模块可直接使用。8.3.0 及更新版本可在默认杭州镜像检查更新。　8.2.2 及更早版本请先手动下载一次，完整解压到新目录。之后使用新的签名更新通道。

> **工位模型库** 可在「系统设置 → 工位模型库」独立下载或更新。首次安装需管理员提供下载码，安装后可离线使用。详见[模型库使用说明](docs/20-工位示意图.md#模型库下载与更新)。

## 🧰 工位设计与现场调试

| [相机参数](docs/13-相机参数.md) | [脚本生成与测试](docs/10-脚本生成与测试.md) |
| :--- | :--- |
| [![相机选型、视野和取图尺寸](.github/images/camera.png)](.github/images/camera.png) | [![AI 输入、独立信号和 C# 预览](.github/images/script.png)](.github/images/script.png) |
| 输入产品尺寸与工作距离，查看视野、像素精度和线扫倍分频。连接相机后，可先对比设备读数与预设，再确认写入计划。 | 从 SOL 读取流程和变量，把多路 AI 标签与独立信号汇总成 NG 位串。先跑离线用例，核对差异后再另存方案副本。 |

| [工位示意图](docs/20-工位示意图.md) | [发货清单](docs/18-发货清单.md) |
| :--- | :--- |
| [![线扫工位的光路和安装距离](.github/images/station.png)](.github/images/station.png) | [![机柜、PLC 与工位的连接关系](.github/images/shipping.png)](.github/images/shipping.png) |
| 在画布上摆放相机、光源和支架，锁定共同焦点后调角度与距离。导出 PNG 沟通布置，也可用 SolidWorks 生成[装配、工程图和 DWG](docs/21-视觉工位安装工程图输出规范.md)。 | 按实物连接机柜、工控机、工位与 PLC，标记现场已有的物料，检查缺件，再导出 Excel 发货明细和汇总。 |

## 🔍 训练图像与标注

真实缺陷样本不足时，可用 **缺陷合成** 补充训练集。在 NG 图圈出缺陷和允许出现的区域，选入同款产品的 OK 底图，先预览，再按指定数量批量生成。每张结果都有同名的 [VT 多边形 XML](docs/09-VT_XML导出.md)，可对照掩膜检查标注范围。新增的[胶滴透光率](docs/使用说明.md#胶滴合成)模式可以保留旧底图的纤维纹理。灰度 LoRA 为实验选项，需单独部署本机推理环境和权重。

| 原始 OK 底图 | 合成后的缺陷图 | 实际变化像素掩膜 |
| :---: | :---: | :---: |
| ![未添加污点的人工样本](website/vt-studio/demo-ok.jpg) | ![移入污点后的样本](website/vt-studio/demo-ng.jpg) | ![白色区域为变化像素](website/vt-studio/demo-mask.png) |

以上为演示样本。训练时建议保留独立的真实现场图做验证，避免同一张底图及其衍生图跨训练集和验证集。

- **[尺寸与原点](docs/使用说明.md#尺寸与原点)** 批量补边或裁切，保留原文件名，同步 VT 标注路径和索引。确认正常的结果可以直接送入缺陷合成。
- **[平板标注](docs/19-平板标注.md)** 用 Android 平板和笔操作 Windows 标注界面。spacedesk 提供画面，标注助手通过 USB 传递笔迹和快捷键。

## 🤖 脚本助手与自动化

在「脚本生成与测试」中打开产品配置，点工具箱里的宠物，可以试试下面这条需求。

> 把胶滴归入污点。接头的独立检测保持不变，帮我检查输出位的顺序。

助手会展示拟修改的规则、C# 差异和测试结果。点击「采用修改」后才更新当前表单。你也可以[导入离线修改单](docs/10-脚本生成与测试.md#脚本助手)，或用 [CLI](docs/04-AI命令行接口.md) 执行批处理。

<details>
<summary><strong>运行环境与可选组件</strong></summary>

| 要做的事 | 需要准备 |
| --- | --- |
| 计算相机参数、画工位草图、制作样本、导出清单 | Windows x64 便携版 |
| 读取或写入海康相机 | 本机 MVS SDK 和可访问的相机，写入前请先备份 |
| 将脚本编译并应用到 SOL 副本 | [VisionMaster 和匹配的 SDK](docs/12-SOL脚本自动应用.md) |
| 原生装配、工程图和 DWG | 本机 SolidWorks 及所用零件的原生文件 |
| 自然语言修改脚本 | 已登录的本机 Codex。需求和必要的规则会发送给模型服务 |

</details>

<details>
<summary><strong>从源码运行</strong></summary>

在 Windows 上准备 Python 3.10 或更高版本，以下命令在仓库根目录运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.\.venv\Scripts\python.exe src/app.py
```

[开发与打包](docs/使用说明.md#开发与打包) · [数据格式](docs/01-实现与数据格式.md) · [验证记录](docs/02-验证记录.md)

</details>

## 💬 反馈与参与

欢迎在 [Issues](https://github.com/tienan2024/va-toolkit/issues) 提交问题或改进建议。请附工具箱版本、操作步骤、预期结果和实际表现。涉及设备时请注明型号和 SDK 版本，上传前请移除客户信息、生产图像、密码和下载码。

提交代码前请查看[文档索引](docs/00-索引.md)，同步更新受影响的说明，并在 PR 中写明验证方法和未覆盖的现场条件。
