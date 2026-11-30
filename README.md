# Zoey Video Workbench · 本地 AI 剪辑工作台

面向实拍口播和课堂视频的 Mac 剪辑工作台：导入素材 → 词级转写与高光初筛 → 人工审稿 → AI 剪辑 → 剪映精剪与本地交付。

以本地模型为默认。保留原话与词时间，删除文字同步裁剪对应音画；人工确认稿按版本冻结，AI 渲染不会替操作人员完成内容审核。

## 在另一台 Mac 部署

要求 Apple Silicon、macOS 14+，建议 24 GB 内存及至少 20 GB 可用磁盘。

```sh
git clone https://github.com/coronakino663-debug/zoey-video-workbench.git
cd zoey-video-workbench
./setup.command
```

完成后打开 `http://127.0.0.1:8765`。也可以双击 `setup.command`；后续使用 `start.command`。

**交给 Agent：**

> 请部署 https://github.com/coronakino663-debug/zoey-video-workbench 。按 AGENTS.md 和 docs/AGENT_DEPLOY.md 完成安装、资源检查及实际验收，随后打开网页。不要修改业务代码，不要替我确认人工审核。

系统安装授权和剪映登录可能需要用户操作。指定会员字体、声音和原生效果不在公开仓库中，安装器会从目标机已下载资源中接入；缺失时清楚报告并暂停完整部署成功状态。首次克隆得到空白工作台，不包含作者的任务或素材。

## 四阶段流程

| 阶段 | 工作内容 |
|---|---|
| 01 素材与分析 | 本地 Whisper 词级转写，qwen3.5:9b 按 Zoey 规则提取完整高光；零高光仍能全文补选 |
| 02 文案编辑 | 逐词回听、校字、删词、三标题，保存和恢复历史版本，人工确认后交接 |
| 03 AI 剪辑 | Rea-Video 分析、模型编排、FFmpeg 渲染；字幕、重点词、声音、蒙版和图解按原词时点组合 |
| 04 剪映与交付 | 可编辑的独立轨道草稿、剪映人工精剪、MP4 回传、复核后保存在本机 |

模型不自由改写数字和原话；低置信内容保留核听。人像处理只按构图和连续位置跟踪，不做人脸身份匹配。新任务默认 20–40 秒，完整表达优先，不能截半句凑时长。

## 常用命令

```sh
./setup.command --plan             # 只读查看部署步骤
./setup.command --no-start         # 安装与检查
./doctor.command                  # 环境与资源诊断
./doctor.command --deep            # 包括完整模型 SHA256
./start.command                   # 启动并打开网页
.venv-asr/bin/python -B deploy/manage.py resources
```

安装器不覆盖旧工作台、原片或人工版本，也不自动升级现有不同版本的 Rea 安装。日志位于 `.deploy/logs/`，需要处理的资源见诊断输出。

## 文档

- [Mac 安装、维护与验收](docs/DEPLOYMENT.md)
- [Agent 执行说明](docs/AGENT_DEPLOY.md)
- [字体、声音与剪映资源](docs/RESOURCES.md)
- [验证记录与能力边界](docs/VALIDATION.md)
- [数据与安全](docs/SECURITY.md)
- [第三方组件](docs/THIRD_PARTY.md)

## 当前边界

工作台是本地桌面流程，不是多人云服务。AI 初筛、自动技术审计和人工审片是不同状态。人物遮挡及部分蒙版已写入底片；字幕、标题与音频可独立编辑。网页预览和剪映原生效果存在外观差异，其他剪映版本需实机导出核验。模型生成内容与耗时受硬件影响，不承诺逐帧或时长完全一致。

公开源码不含私拍视频、人物照片、任务数据库、密钥、模型权重和会员资源。部署工具会下载公开模型；剪映资源由目标机授权账号取得。没有真实素材/人工确认时，应如实报告验收未完成。

## 贡献与许可

欢迎通过 issue 提交脱敏复现步骤，PR 应说明影响阶段、版本兼容及验证结果。安装相关改动优先限制在 `deploy/` 与文档；业务改动需要单独评审。

原创源码采用 [Apache-2.0](LICENSE)。第三方软件、模型及剪映资源保持各自许可证。
