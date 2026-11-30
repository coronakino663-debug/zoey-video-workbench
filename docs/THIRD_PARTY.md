# 第三方组件与资源

本项目原创代码按仓库 LICENSE 发布。安装器下载的第三方软件、模型、字体及剪映资源分别遵循各自条款，不因本仓库开源而改变。

| 组件 | 来源 | 说明 |
|---|---|---|
| Rea-Video | https://github.com/JuneYaooo/rea-video | Apache-2.0；固定提交安装，保留上游 LICENSE/NOTICE |
| pyJianYingDraft | https://github.com/GuanYixuan/pyJianYingDraft | Apache-2.0；由 Python 依赖安装，不复制其源码进业务目录 |
| Ollama | https://github.com/ollama/ollama | 固定官方发行版；随包保留其许可证和依赖声明 |
| Whisper MLX | https://huggingface.co/mlx-community | 模型卡与权重使用条件见对应仓库 |
| qwen3.5:9b | https://ollama.com/library/qwen3.5 | 固定模型摘要；模型许可见随模型层提供的内容 |
| YuNet | https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet | 按上游模型说明下载，固定 SHA256 |
| FFmpeg | https://ffmpeg.org/ | 通过 Homebrew/imageio-ffmpeg 安装，构建选项和许可见对应发行包 |
| 剪映与字体/音效/花字 | 目标机剪映素材库 | 不随公开源码分发；由用户账号下载并按哈希接入 |

完整版本及模型摘要见 `deploy/` 锁文件。公开仓库不表示与上述项目存在官方合作，也不保证任意版本剪映可读取当前草稿格式。
