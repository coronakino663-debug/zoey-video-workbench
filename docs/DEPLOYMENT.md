# Mac 部署与维护

这是给新 Mac 安装相同工作台的部署层。业务 Python、页面交互和剪辑算法不由安装器修改。建议在 Apple Silicon、macOS 14 或更新版本、24 GB 或更多统一内存的机器上使用；首次准备至少 20 GB 空间。Intel 和 Rosetta 暂不支持此 MLX 配置。

## 一条安装命令

在仓库目录运行：

```sh
./setup.command
```

也可在 Finder 双击 `setup.command`。首次安装依赖网络；以后普通本地流程不需要云模型密钥。`./setup.command --plan` 只打印计划；`--no-start` 安装并检查但不启动。

安装器检查系统 → 准备 Homebrew/uv/FFmpeg → 安装 Python 3.12.14 和锁定依赖 → 安装固定提交 Rea-Video → 下载校验 Whisper、qwen3.5:9b、Ollama、YuNet → 编译画面定位工具 → 识别剪映资源 → 诊断 → 启动网页。

Apple Command Line Tools 安装窗口、Homebrew 所需的系统权限、剪映登录由电脑所有者操作。Agent 可以执行其他步骤。缺少权限或资源会返回非零状态和下一步，不会假报完整安装成功。

## 系统准备

安装器使用 [Homebrew 官方安装方法](https://brew.sh/)，脚本地址和 SHA256 固定在 `deploy/bootstrap.lock.env`。如果系统要求安装 Command Line Tools，完成窗口安装后重跑 `./setup.command`。Homebrew 需要管理员授权时在终端按提示输入，密码不保存到仓库或日志。

Python 通过 [uv 的受管安装](https://docs.astral.sh/uv/guides/install-python/)准备。应用依赖与 Rea 依赖分别锁定，避免两个工具互相覆盖 OpenCV。FFmpeg/ffprobe 由 Homebrew 提供；应用渲染还使用锁定的 imageio-ffmpeg 二进制。Homebrew 工具版本可能因安装时间不同而变化，应保留 doctor 输出。

Whisper 使用 [Hugging Face 的固定 revision 下载](https://huggingface.co/docs/huggingface_hub/guides/download)；权重和配置逐文件核验 SHA256。Ollama 和模型文件也按摘要核验，不用可变的模型标签静默替换已有权重。

## 运行与诊断

```sh
./start.command
./doctor.command
./doctor.command --deep
./doctor.command --json
.venv-asr/bin/python -B deploy/manage.py resources
```

网页：`http://127.0.0.1:8765`；本地 Ollama：`127.0.0.1:11434`。启动器只复用自己的工作台进程；端口被其他项目占用时停止并说明，不杀进程、不切端口、不创建第二个工作线程。已有 Ollama 仅在模型摘要一致时复用。

普通 doctor 检查依赖版本、资源校验、模型版本和文件大小；`--deep` 额外读取全部模型文件核对 SHA256，耗时更长。报告中的“环境通过”不等于真实模型质量、成片美感或人工审片通过。

日志保存在 `.deploy/logs/`。安装中断可重跑；已校验下载复用，错误下载不作为成功缓存。新机器创建全新任务库，不导入历史任务、不补造人工确认。

## 指定资源接入

请阅读 [RESOURCES.md](RESOURCES.md)。资源安装依赖目标机实际登录和授权，公开仓库不附带会员字体、音效、花字、人物照片及私人实拍参考片。缺少必需字体时 03 不具备相同效果，doctor 保持失败。不得换用系统字体然后宣称与原机一致。

已有资源目录也可以明确指定，脚本只按既定摘要读取匹配资源：

```sh
.venv-asr/bin/python -B deploy/manage.py resources --from-dir '/本机已授权资源目录'
```

只改变新克隆目录的资源文件和本机路径清单，不改写原资源文件。风险提示所用 Arial Unicode MS 必须由目标机合法安装到 `/Library/Fonts/Arial Unicode.ttf`；脚本不会绕过权限或自动下载未知字体。

## 保护已有环境

- 有 `data/workbench.sqlite3` 或旧 `.venv-asr`、但没有部署标记的目录禁止自动安装，请另行克隆。原工作台只运行只读检查。
- 已有不同版本或有修改的 Rea-Video/skill 不覆盖；先由操作人员选择如何保留旧安装。
- 现有任务、原片、数据库、剪映工程、系统字体不被删除或迁移。
- `config.local.json` 仅支持 `WORKBENCH_WHISPER_MODEL` 和 `WORKBENCH_ASR_PROMPT`，不执行配置里的 shell。
- 环境升级前退出该克隆目录的后台服务并备份任务；安装器不自动更新仓库或业务代码。

## 四阶段验收

1. 01：导入一条目标机自有实拍视频，词级转写可回听，真实高光或全文补选可用。
2. 02：复制一条测试高光，删词后对应音画被剪去；保存、刷新、恢复版本不丢修改；操作人员自己确认文稿。
3. 03：在该确认版本上完成真实渲染，核对原声、数字、字幕、风险条、联动效果及旁人遮挡。保持自动技术检查和人工审核分开。
4. 04：在目标机剪映实际打开草稿，验证字幕/文字/音频独立编辑；人工导出 MP4 后回传并核对，再由用户确认交付。

剪映参考实机版本为 11.8.0。其他版本的草稿兼容性必须重新导出验证；不承诺任意新版像素一致。空任务网页能打开只算启动通过，不能代替上述验收。

## 更新与卸载

先退出当前克隆目录的工作台与安装器启动的 Ollama，备份 `data/` 和自有素材，再更新代码。不要用 `git reset --hard` 清理用户修改。重跑安装器前确认任务队列空闲；它不会替你关闭运行中的剪辑任务。

删除一个新克隆目录会删除其中的数据与下载模型；应由用户在备份后自行决定。共享的 `~/.local/share/rea-video`、skill、Homebrew 和剪映不随项目目录删除，不提供一条命令清空这些共享环境。
