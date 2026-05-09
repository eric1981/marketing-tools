"""
marketing-tools — 视频/音频文本提取工具
支持本地文件上传和链接下载后提取
"""
import os
import json
import uuid
import shutil
import tempfile
import subprocess
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory

# 尝试导入 whisper
try:
    from faster_whisper import WhisperModel
    WHISPER_AVAILABLE = True
except ImportError:
    WHISPER_AVAILABLE = False

app = Flask(__name__, static_folder='frontend', static_url_path='')

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / 'data'
UPLOAD_DIR = DATA_DIR / 'uploads'
OUTPUT_DIR = DATA_DIR / 'outputs'
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 模型缓存
MODEL_DIR = DATA_DIR / 'models'
WHISPER_MODEL = None

def get_whisper():
    global WHISPER_MODEL
    if WHISPER_MODEL is None and WHISPER_AVAILABLE:
        model_path = str(MODEL_DIR / 'whisper-small')
        WHISPER_MODEL = WhisperModel("small", device="cpu", download_root=str(MODEL_DIR))
    return WHISPER_MODEL


# 工具函数
def find_ffmpeg():
    """查找 ffmpeg 可执行文件"""
    for p in ['ffmpeg', os.path.expanduser('~/.local/bin/ffmpeg'), '/usr/local/bin/ffmpeg', '/usr/bin/ffmpeg']:
        if shutil.which(p) or os.path.exists(p):
            return p
    return 'ffmpeg'

FFMPEG_PATH = find_ffmpeg()

def extract_audio(video_path, audio_path):
    """从视频中提取音频，返回音频文件路径"""
    cmd = [
        FFMPEG_PATH, '-y', '-i', video_path,
        '-vn', '-acodec', 'pcm_s16le',
        '-ar', '16000', '-ac', '1',
        audio_path
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=300, check=True)
        return audio_path
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        raise RuntimeError(f"ffmpeg 提取音频失败: {e}")


def transcribe(audio_path):
    """转写音频为文本"""
    model = get_whisper()
    if not model:
        return [{"text": "Whisper 模型未加载", "start": 0, "end": 0}]
    
    segments, info = model.transcribe(audio_path, beam_size=5, language="zh")
    result = []
    for seg in segments:
        result.append({
            "text": seg.text.strip(),
            "start": round(seg.start, 2),
            "end": round(seg.end, 2),
        })
    return result


def get_ytdlp_cookies():
    """查找可用的 cookie 文件并转为 Netscape 格式"""
    import glob
    # 搜索可能的 cookie 文件
    candidates = list(Path(os.path.expanduser('~/social-monitor/social-auto-upload/cookies')).glob('douyin_*.json'))
    if not candidates:
        return None

    cookie_path = DATA_DIR / 'cookies_douyin.txt'
    # 检查缓存是否过期
    if cookie_path.exists() and (os.path.getmtime(candidates[0]) < os.path.getmtime(cookie_path)):
        return str(cookie_path)

    with open(candidates[0]) as f:
        data = json.load(f)
    cookies = data.get('cookies', [])

    netscape = []
    for c in cookies:
        domain = c.get('domain', '')
        if 'douyin.com' not in domain and 'bytedance' not in domain:
            continue
        if not domain.startswith('.'):
            domain = '.' + domain
        secure = 'TRUE' if c.get('secure', False) else 'FALSE'
        name = c.get('name', '')
        value = c.get('value', '')
        path = c.get('path', '/')
        expiry = c.get('expires', 0)
        if expiry <= 0:
            expiry = 4102444800
        netscape.append(f'{domain}\tTRUE\t{path}\t{secure}\t{expiry}\t{name}\t{value}')

    with open(cookie_path, 'w') as f:
        f.write('# Netscape HTTP Cookie File\n' + '\n'.join(netscape) + '\n')
    return str(cookie_path)


def download_video(url, output_path):
    """用 yt-dlp 下载视频（自动添加可用 cookie）"""
    cmd = ['yt-dlp', '-f', 'best[ext=mp4]/best', '-o', output_path]
    cookie_file = get_ytdlp_cookies()
    if cookie_file:
        cmd += ['--cookies', cookie_file]
    cmd.append(url)
    try:
        subprocess.run(cmd, capture_output=True, timeout=600, check=True)
        # yt-dlp 可能追加扩展名
        p = Path(output_path)
        for f in p.parent.glob(p.stem + ".*"):
            return str(f)
        return output_path
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"下载失败: {e.stderr.decode('utf-8', errors='replace')}")


# ── API ───────────────────────────────────────────

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/api/extract', methods=['POST'])
def api_extract():
    """提取文本：支持本地文件或链接"""
    task_id = str(uuid.uuid4())[:8]
    task_dir = OUTPUT_DIR / task_id
    os.makedirs(task_dir, exist_ok=True)

    source = request.form.get('source', 'file')
    media_path = None
    progress_path = task_dir / 'progress.json'

    def set_progress(msg, pct=0):
        with open(progress_path, 'w') as f:
            json.dump({'message': msg, 'percent': pct}, f)

    try:
        set_progress('准备中...', 0)
        if source == 'url':
            url = request.form.get('url', '')
            if not url:
                return jsonify({'error': '请输入链接'}), 400
            temp_path = str(task_dir / 'download')
            set_progress('正在下载...', 10)
            dl_path = download_video(url, temp_path)
            media_path = dl_path
            src_label = f"链接: {url[:50]}"
            set_progress('下载完成，提取音频中...', 40)
        else:
            file = request.files.get('file')
            if not file:
                return jsonify({'error': '请上传文件'}), 400
            ext = Path(file.filename).suffix or '.mp4'
            save_path = str(task_dir / f'input{ext}')
            file.save(save_path)
            media_path = save_path
            src_label = f"文件: {file.filename}"
            set_progress('提取音频中...', 30)

        audio_exts = {'.mp3', '.wav', '.m4a', '.ogg', '.flac', '.aac'}
        media_ext = Path(media_path).suffix.lower()

        if media_ext in audio_exts:
            audio_path = media_path
        else:
            audio_path = str(task_dir / 'audio.wav')
            extract_audio(media_path, audio_path)
            set_progress('音频提取完成，正在识别文字...', 60)

        segments = transcribe(audio_path)
        set_progress('识别完成', 90)
        full_text = '\n'.join(s['text'] for s in segments)

        result = {
            'task_id': task_id,
            'source': src_label,
            'duration': round(segments[-1]['end'], 2) if segments else 0,
            'segments': segments,
            'full_text': full_text,
            'segment_count': len(segments),
        }
        with open(task_dir / 'result.json', 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False)
        set_progress('完成', 100)

        return jsonify(result)

    except Exception as e:
        set_progress(f'错误: {str(e)}', -1)
        return jsonify({'error': str(e)}), 500


@app.route('/api/progress/<task_id>')
def api_progress(task_id):
    progress_path = OUTPUT_DIR / task_id / 'progress.json'
    if progress_path.exists():
        with open(progress_path) as f:
            return jsonify(json.load(f))
    return jsonify({'message': '', 'percent': 0})


@app.route('/api/result/<task_id>')
def api_result(task_id):
    result_path = OUTPUT_DIR / task_id / 'result.json'
    if result_path.exists():
        with open(result_path, encoding='utf-8') as f:
            return jsonify(json.load(f))
    return jsonify({'error': '结果不存在'}), 404


if __name__ == '__main__':
    print(f"Whisper 可用: {WHISPER_AVAILABLE}")
    print(f"启动服务: http://localhost:5410")
    print(f"数据目录: {DATA_DIR}")
    app.run(host='0.0.0.0', port=5410, debug=True)
