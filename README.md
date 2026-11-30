<div align="center">

# Zoey Video Workbench

### 把实拍素材，剪成表达完整的短视频。

在 Mac 本地完成转写、选片、文字剪辑与 AI 包装，接上剪映继续精剪。
<br>
**AI 负责整理与执行，你掌握文案、标题和最终成片。**

[![Deployment checks](https://github.com/coronakino663-debug/zoey-video-workbench/actions/workflows/deployment-checks.yml/badge.svg)](https://github.com/coronakino663-debug/zoey-video-workbench/actions/workflows/deployment-checks.yml)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20%C2%B7%20Apple%20Silicon-1d3931)](docs/DEPLOYMENT.md)
[![Local model](https://img.shields.io/badge/Local%20model-Qwen%203.5%209B-437a67)](deploy/runtime.lock.json)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue)](LICENSE)

[快速开始](#快速开始) · [剪辑流程](#一条素材怎样成为成片) · [Zoey 剪辑风格](#让效果跟着表达走) · [部署文档](docs/DEPLOYMENT.md) · [反馈问题](https://github.com/coronakino663-debug/zoey-video-workbench/issues)

<img src="docs/brand/workbench-overview.svg" width="100%" alt="Zoey 工作台流程示意：素材分析、文字剪辑、AI 剪辑、剪映与交付；人工确认贯穿文案和成片审核。">

<sub>原创流程示意图 · 不含私人素材；具体画面效果取决于素材、资源与审核结果。</sub>

</div>

## 这是什么

Zoey Video Workbench 是面向**中文实拍口播、课堂讲解和知识分享**的本地剪辑工作台。它把「看长视频找高光、整理文案、制作精剪、反复审片」放进同一个任务，让每条候选都能单独审核、保存版本、继续修改。

所有剪接基于你导入的实拍画面与原声。你可以从转写文字入手，删掉重复或冗余内容，让对应的音画一起裁剪，再把人工确认的版本交给 AI 安排字幕、重点词、声音和图解。需要继续微调时，可导出剪映草稿；精剪后的 MP4 回传工作台复核并在本地留存。

**Zoey** 指项目内持续整理的剪辑偏好：先保证表达完整，再用画面和声音强调语义。规则保留在 [剪辑执行手册](review_engine/zoey-preferences.md) 中，模型决策、预览和后续修改据此核对。

## 快速开始

### 把仓库链接交给 Agent

在能操作本机终端的 Agent 中发送：

```text
请部署 https://github.com/coronakino663-debug/zoey-video-workbench 。
先阅读 AGENTS.md 和 docs/AGENT_DEPLOY.md，完成安装、资源检查和实拍验收，随后打开工作台。
不要修改业务代码，不要替我确认人工审核；需要系统授权或剪映登录时告诉我。
```

### 自己安装

```sh
git clone https://github.com/coronakino663-debug/zoey-video-workbench.git
cd zoey-video-workbench
./setup.command
```

| 准备项 | 要求 |
|---|---|
| 电脑 | Apple Silicon Mac，macOS 14+；当前配置不支持 Intel / Rosetta |
| 内存与磁盘 | 建议 24 GB 统一内存，首次安装至少预留 20 GB 磁盘 |
| 模型 | 安装器下载并校验本地 Whisper、Qwen 与所需工具；默认流程无需云 API Key |
| 剪映资源 | 在目标机登录自己的授权账号，下载指定字体、声音和效果，按 [资源说明](docs/RESOURCES.md) 接入 |

安装并检查通过后，网页运行在 `http://127.0.0.1:8765`。后续双击 `start.command` 即可启动。首次克隆得到空白工作台，原作者的素材与任务不会随仓库导入。

> 首次安装需要网络，系统授权和剪映登录可能需要手动完成。缺少指定资源时会列出缺项；网页能打开与完整剪辑能力通过验收是两项检查。

## 一条素材怎样成为成片

| 阶段 | AI 与工作台做什么 | 你决定什么 |
|---|---|---|
| **01 · 素材与分析** | 本地词级转写、按 Zoey 规则提取高光，保留原话和源片时间；没有合适高光时可全文补选 | 回听疑点，筛选要保留的候选 |
| **02 · 文案编辑** | 提出删减与核听建议、提炼主题、给出三个候选标题；文字删减映射到对应音画 | 校字、删词，确定项目名、发布标题与文案，保存并确认版本 |
| **03 · AI 剪辑** | 在确认稿上编排字幕、字效、声音、蒙版和图解，渲染预览并执行技术检查 | 审片、调整效果节点，决定是否继续精剪 |
| **04 · 剪映与交付** | 按需生成草稿，接收人工精剪后的 MP4，关联版本并在本地留存 | 在剪映精剪，回传后复核最终交付 |

新任务默认以 **20–40 秒**为目标，表达完整优先。候选数量由内容决定；不同候选可以处于不同阶段，已有确认版本不会被其他片段的重试覆盖。

<table>
<tr>
<td width="50%" valign="top">
<h3>✂️ 像改文稿一样剪视频</h3>
<p>原话、词时间和剪接区间保持关联。删词同步删掉对应音画；文字校正用于字幕与审稿，原声仍可回听核对。</p>
</td>
<td width="50%" valign="top">
<h3>↺ 每次确认都有版本</h3>
<p>保存草稿、人工确认与技术检查分别记录。修改只作用于当前候选，历史确认稿保留，方便恢复和比较。</p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>🎬 在原片上安排画面语言</h3>
<p>从原话的疑问、观点、并列和反差出发选择设计。画面动作与声音共用时间点，普通讲述段保留呼吸感。</p>
</td>
<td width="50%" valign="top">
<h3>⌘ 从网页接到剪映</h3>
<p>把字幕、标题和音频等材料交到可编辑轨道，再由剪映导出 MP4 回传工作台。原生效果与合成底片分别标明。</p>
</td>
</tr>
</table>

## 让效果跟着表达走

03 的设计依据是**这句话在表达什么、哪里值得强调、何时恢复普通画面**。开头可以集中吸引注意，中段按语义安排变化；同一种效果不会机械地套在每句口播上。

| 设计方向 | Zoey 规则中的具体表现 |
|---|---|
| **对白与标题** | 对白保持单行，位于底部风险提示上方；标题由人工选定后入画，为发布界面与人物头部留空间 |
| **重点词与花字** | 从原词提取重点，淡黄强调、弹入与叮声、并列展开或分步出现；避免整句重复堆叠 |
| **人物聚焦** | 短时柔边蒙版集中到头肩与有意义的手势，配套敲声；结束后恢复原构图 |
| **反差组合** | 居中缩小、扩音器音色与放缓颤抖同步启停，外侧背景稳定 |
| **疑问与贴纸** | 真实提问可使用问号、暗角和敲声，注意贴纸前后层级；口头禅式疑问不自动套效果 |
| **关系与图解** | 重点概念、动态虚线和灰底图解随讲解逐步展开，避开脸、主要手势、标题与风险提示 |
| **声音与节奏** | 音效对齐语义落点，口播保持主导；按内容安排入场、停留、退场与普通讲述 |

这些是设计与核对规则，实际预览包含合成复现；指定字体、声音和剪映原生效果需要相应资源。单条视频确认的例外不会直接变成所有视频的默认设置。完整要求见 [Zoey 手册](review_engine/zoey-preferences.md)，资源条件见 [RESOURCES.md](docs/RESOURCES.md)。

### 保留表达的几条底线

- **原话可追溯**：数字、术语、否定和条件不由模型随意改写；拿不准的地方保留核听提示。
- **删减有依据**：避免截残句、抽走关键前提，不能为了时长破坏完整表达。
- **画面要清楚**：保留原底片颜色与关键图表，字幕、动画和风险提示避免互相遮挡。
- **审核有边界**：AI 建议、自动技术检查和人工通过分别展示；输出前保留人的最终决定。

## 它是怎么工作的

```mermaid
flowchart TB
    A["01 / 02 · Whisper + Qwen<br/>实拍转写 → 高光建议 → 人工确认"]
    B["03 · Rea-Video + 本地 Agent<br/>已审文案 / 源片映射 / Zoey 方案"]
    C["FFmpeg 渲染与技术检查<br/>人工审片 → 按需交接剪映"]
    D["04 · 精剪回传与本地交付<br/>剪映草稿 → MP4 → 人工复核"]
    A --> B --> C --> D
    style A fill:#e1f4eb,stroke:#588472,color:#173d30
    style B fill:#e1f4eb,stroke:#588472,color:#173d30
    style C fill:#e8eef5,stroke:#71839c,color:#23334a
    style D fill:#e1f4eb,stroke:#588472,color:#173d30
```

| 组件 | 在工作台中的职责 |
|---|---|
| **Whisper / MLX** | 在 Apple Silicon 上运行本地语音识别，产生带时间的转写 |
| **Qwen 3.5 9B / Ollama** | 理解文案，提出标题与剪辑设计；决策受 Zoey 规则和原词映射约束 |
| **Rea-Video** | 提供视频分析工具与分析流程，向工作台的剪辑编排提供依据 |
| **FFmpeg** | 执行音画裁剪、合成与预览渲染 |
| **pyJianYingDraft** | 构建可交接到剪映的草稿结构 |
| **SQLite + 本地服务** | 保存任务、候选、确认版本与交付记录 |

Rea-Video 是其中的分析组件。工作台负责把分析结果、已审文案、Zoey 规则、渲染和剪映交付串起来。部署使用固定版本与模型校验值，详见 [运行环境清单](deploy/runtime.lock.json)。

## 当前验证与适用范围

- **已验证**：14 项部署检查；独立应用与 Rea 环境安装；空白工作台启动；合成媒体处理；本机八项指定资源的隔离接入。GitHub Actions 持续检查公开文件范围、部署回归与语法。
- **目标机仍需验收**：尚未在第二台实体 Mac 上完成从实拍分析到剪映导出的全流程。其他剪映版本的兼容性、模型输出质量与效果外观，需要实机审片。
- **草稿能力**：字幕、标题与音频等可独立编辑；人物遮挡及部分蒙版写入安全底片，部分视觉效果属于合成复现，不能把所有画面元素都视为剪映原生效果。
- **人物处理**：按构图、检测框与连续位置定位，旁人遮挡仍需复核。没有使用人物身份识别来匹配照片。
- **数据范围**：当前面向本地单机流程；公开仓库不含密钥、任务数据库、私拍视频、人物照片、模型权重和会员资源。

详细证据与限制见 [验证记录](docs/VALIDATION.md)。

## 常见问题

<details>
<summary><b>需要 OpenAI API Key 才能用吗？</b></summary>

默认部署使用本地 Whisper 与 Qwen，不需要云 API Key。首次安装会联网下载工具和模型；如果自行启用可选云模型，另按所用服务配置与计费。不要把密钥提交到 GitHub。

</details>

<details>
<summary><b>删掉文字，视频真的会一起删吗？</b></summary>

是。剪接依据原词时间与保留区间执行，对应的音画一起删除。修改错别字用于字幕与审稿，不会自动合成新的口播声音；可以随时回听原声核对。

</details>

<details>
<summary><b>所有剪辑都能自动完成吗？</b></summary>

AI 可以完成转写、高光建议、方案编排和渲染。人工仍需筛选文案、核听数字与术语、选择标题并复核成片。技术检查通过只表示对应检查项通过，不等于内容或美感已被人工认可。

</details>

<details>
<summary><b>另一台 Mac 会得到和作者完全一样的效果吗？</b></summary>

仓库提供相同业务代码、规则、锁定环境和资源接入方式。指定会员资源需在目标机用自己的授权账号下载；剪映版本、硬件与素材也会影响结果。资源缺失会明确报告，不能承诺尚未验收的外观完全一致。

</details>

<details>
<summary><b>工作台与剪映怎么衔接？</b></summary>

工作台生成草稿后在剪映打开，由人工继续精剪并导出 MP4，再回传到 04 阶段复核留存。当前采用草稿与成片交接，未实现剪映内置的一键回传插件。

</details>

## 文档与维护

| 文档 | 内容 |
|---|---|
| [Agent 部署](docs/AGENT_DEPLOY.md) | 把仓库链接交给另一台 Mac 的 Agent |
| [安装与维护](docs/DEPLOYMENT.md) | 安装、启动、诊断、更新和四阶段验收 |
| [字体与声音](docs/RESOURCES.md) | 指定资源、会员账号与本机接入 |
| [Zoey 执行手册](review_engine/zoey-preferences.md) | 原话、字效、声音、构图和案例规则 |
| [验证记录](docs/VALIDATION.md) | 已做检查与尚未完成的验收 |
| [数据与安全](docs/SECURITY.md) | 公开内容范围与本地数据保护 |
| [第三方组件](docs/THIRD_PARTY.md) | 组件来源和各自的许可条件 |

<details>
<summary>常用命令</summary>

```sh
./setup.command --plan             # 只读查看安装步骤
./setup.command --no-start         # 安装与检查
./start.command                   # 启动并打开网页
./doctor.command                  # 环境与资源诊断
./doctor.command --deep            # 包括完整模型 SHA256
.venv-asr/bin/python -B deploy/manage.py resources
```

安装器保护已有工作台与不同版本的共享环境。日志位于 `.deploy/logs/`；维护前备份自己的素材、任务和草稿。

</details>

## 更新记录

- **2026-11-30**：公开仓库上线；提供 Mac 部署入口、Agent 执行说明、固定依赖与模型清单、指定资源接入和部署自动检查。
- **2026-11-30**：完善项目介绍、流程示意、Zoey 剪辑风格与常见问题。

## 参与与致谢

欢迎在 [Issues](https://github.com/coronakino663-debug/zoey-video-workbench/issues) 提交使用反馈和脱敏复现步骤；PR 请说明影响阶段、兼容性及验证结果。提交案例前请先移除私密素材、个人路径、密钥和会员资源。

感谢 [Rea-Video](https://github.com/JuneYaooo/rea-video)、[pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft)、[Ollama](https://github.com/ollama/ollama)、[MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) 与 [FFmpeg](https://ffmpeg.org/) 等开源项目。首页的信息组织参考 Rea-Video，文案与流程示意图为本项目原创。

原创源码采用 [Apache-2.0](LICENSE)；第三方软件、模型与剪映资源遵循各自许可。本项目与所列第三方项目不存在官方合作关系。

<div align="center">

**让 AI 承担重复工作，把表达与审美留在你的手里。**

如果这个流程对你有帮助，欢迎 [Star](https://github.com/coronakino663-debug/zoey-video-workbench/stargazers) 或分享使用反馈。

</div>
