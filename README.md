# Marketing Tools

视频/音频文本提取工具。支持上传本地文件或粘贴在线链接，自动下载并转写为文字（Whisper 语音识别）。

## 项目结构

```
marketing-tools/
├── server.py              # Flask 后端 API + 前端静态服务 :5410
├── start.sh               # 启动脚本
├── requirements.txt       # Python 依赖
├── frontend/
│   └── index.html         # Vue 3 单页前端（Airbnb 风格，拖拽上传）
└── data/
    ├── models/            # Whisper 模型缓存
    ├── uploads/           # 上传文件临时存储
    └── outputs/           # 提取结果
```

## 启动

```bash
cd ~/marketing-tools
pip install -r requirements.txt
./start.sh
```

或直接：

```bash
cd ~/marketing-tools
.venv/bin/python server.py
```

打开 http://localhost:5410 使用。

## 使用方式

1. **上传文件**：拖拽或选择视频/音频文件，自动转写
2. **粘贴链接**：支持抖音、YouTube、Bilibili 等平台链接
   - 可直接粘贴抖音分享文案（如 `2.58 :8pm rrr:/ ... https://v.douyin.com/xxx/ 复制此链接...`），前端自动提取真实 URL

## 跨平台支持

### Linux (Ubuntu/WSL)
- ✅ **完全支持**。所有依赖（Flask、faster-whisper、yt-dlp）均为跨平台 Python 包
- ✅ ffmpeg 自动下载静态二进制到 `~/.local/bin/`
- ✅ 抖音链接下载：WSL 侧 yt-dlp 直接下载，失败时 fallback Windows 侧 Playwright（可选，非必须）

### macOS
- ✅ **完全支持**。
- 安装依赖后可直接运行
- 注意：ffmpeg 建议用 `brew install ffmpeg` 安装（静态二进制下载脚本未在 macOS 测试过）
- 抖音链接使用 yt-dlp 直下即可，无需 Windows fallback

### 纯 Linux（非 WSL）
- ✅ **完全支持**。同 Ubuntu，无 WSL 限制

## 额外依赖

| 依赖 | 安装方式 | 说明 |
|------|----------|------|
| ffmpeg | 自动下载静态二进制到 `~/.local/bin/` 或 `brew install ffmpeg` | 音频提取必需 |
| faster-whisper | `pip install` 自动下载 small 模型（~500MB） | 首次运行自动下载到 `data/models/` |

## 技术说明

- **语音识别**：faster-whisper small 模型，CPU 运行，支持中文
- **链接下载**：yt-dlp（支持 1800+ 站点）+ Playwright fallback（抖音专用）
- **异步处理**：链接模式异步（task_id + 轮询进度），文件模式同步
- **链接提取**：粘贴抖音/快手等分享文案时，前端自动用正则提取 URL，无需手动清理
