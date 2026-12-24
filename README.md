# STP 转可编辑 DXF 工程图

**stp-to-dxf** 是一个可在 Codex 中调用的制图技能。它附带独立的 Python 脚本，可将单个 STEP 文件、模型目录或 ZIP 批量转换为二维 DXF 校核稿。

[下载 v2.1.0 技能包](https://github.com/Slowpulp/stp-to-dxf/releases/download/v2.1.0/stp-to-dxf-v2.1.0.zip) · [技能工作流程](skills/stp-to-dxf/SKILL.md) · [脚本源码](skills/stp-to-dxf/scripts/step_draft.py)

## 能生成什么

| 内容 | v2.1.0 脚本行为 |
| --- | --- |
| 图纸 | 每个模型文件生成一张 DXF R2010，默认毫米、A3 横向、第一角法 |
| 视图 | 三个正投影视图、隐藏线、独立比例轴测图 |
| 标注 | 三个可编辑的外形尺寸，主视坐标下的宽、高、深 |
| 版面 | 简易属性图框、分层图元、锁定布局视口 |
| 核对 | 输出清单、结构检查、尺寸编辑测试，可选 PNG 预览 |

校核稿需要工程人员复核。完整加工图还需按模型及制图要求补充孔槽定位、剖视、公差、工艺和指定图框。脚本保留装配位置，不自动拆件。二维图与源 STEP 无自动关联。

## 在 Codex 中使用

将发布包解压得到的 `stp-to-dxf` 文件夹放到个人技能目录，例如 `~/.codex/skills/`。确保最终路径为 `~/.codex/skills/stp-to-dxf/SKILL.md`。已有同名技能时先核对本地改动。也可以从源码仓库复制整个 [skills/stp-to-dxf](skills/stp-to-dxf/) 目录。

在新会话中使用下面的提示词，并提供模型和所需样图。

> $stp-to-dxf 清点本项目的 STEP 模型，按附件样图选择投影法、主视向和纸幅。先试绘代表件，核对尺寸及字体，再批量生成可编辑 DXF、预览和清单。列出需补标的特征和待确认项。

## 独立运行

下方命令从源码仓库根目录执行。使用独立 Python 虚拟环境，已在 Windows 及 64 位 Python 3.14 测试。依赖版本见 [requirements.txt](requirements.txt)。如果只下载了技能包，可在其目录中执行 `python -m pip install cadquery-ocp-novtk numpy ezdxf PyMuPDF`，并将脚本路径改为 `scripts/step_draft.py`。

```sh
git clone https://github.com/Slowpulp/stp-to-dxf.git
cd stp-to-dxf
python -m venv .venv
```

Windows PowerShell 中执行 `.\.venv\Scripts\Activate.ps1`，macOS 或 Linux 中执行 `source .venv/bin/activate`。激活后安装依赖，先运行自带测试。

```sh
python -m pip install -r requirements.txt
python -E -s -X utf8 test_step_draft.py
```

测试在临时目录创建带孔板，验证原生尺寸、圆孔、视口、同名文件、异常隔离和防覆盖行为。运行实际任务时，把示例输入换成自己的文件或目录。每次指定一个还不存在的输出目录。

```sh
python -E -s -X utf8 skills/stp-to-dxf/scripts/step_draft.py "part.step" --out "work/trial" --preview
python -E -s -X utf8 skills/stp-to-dxf/scripts/step_draft.py "models.zip" --out "work/batch" --projection third --paper A2 --right 1 0 0 --up 0 0 1 --preview
```

- `--paper` 支持 A4 至 A0 横向纸幅。投影法可选 `first` 或 `third`。
- `--right` 和 `--up` 成对指定主视图的两个正交方向。不同视向的模型应分组处理。
- `--preview` 生成模型空间 PNG。只需要 DXF 时可省略此选项和 PyMuPDF。
- 检查 `manifest.json` 中每个输入的状态。标为 `review` 的图纸待校核，`error` 项附有失败原因。部分失败会保留成功的文件并返回退出码 1。

## 在 CAD 中复核

核查单位、投影、视图比例、尺寸和文字后再使用。FreeCAD 26.3 导入 DXF 时可勾选 **Texts and dimensions**。该版本的导入器可能跳过标题栏块属性或引线，需与预览对照。本版本输出 DXF，不生成 FCStd 文件。
