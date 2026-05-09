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
import threading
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
    """查找可用的 cookie 文件，返回列表（多个平台 cookie 可叠用）"""
    candidates = []
    # YouTube cookie（支持 JSON 和 Netscape 格式）
    yt_cookie_src = DATA_DIR / 'cookies_youtube.txt'
    yt_cookie_netscape = DATA_DIR / 'cookies_youtube_netscape.txt'
    if yt_cookie_src.exists():
        # 检查是不是 JSON 格式
        try:
            with open(yt_cookie_src) as f:
                first = f.read(100).strip()
            if first.startswith('[') or first.startswith('{'):
                # JSON 格式 → 转 Netscape
                with open(yt_cookie_src) as f:
                    cookies = json.load(f)
                if isinstance(cookies, dict):
                    cookies = cookies.get('cookies', [])
                netscape = ['# Netscape HTTP Cookie File']
                for c in cookies:
                    domain = c.get('domain', '')
                    if not domain.startswith('.'):
                        domain = '.' + domain
                    secure = 'TRUE' if c.get('secure', False) else 'FALSE'
                    name = c.get('name', '')
                    value = c.get('value', '')
                    path = c.get('path', '/')
                    expiry = int(c.get('expirationDate', c.get('expires', 4102444800)))
                    if expiry <= 0:
                        expiry = 4102444800
                    netscape.append(f'{domain}\tTRUE\t{path}\t{secure}\t{expiry}\t{name}\t{value}')
                with open(yt_cookie_netscape, 'w') as f:
                    f.write('\n'.join(netscape) + '\n')
                candidates.append(str(yt_cookie_netscape))
            else:
                candidates.append(str(yt_cookie_src))
        except:
            candidates.append(str(yt_cookie_src))
    # Douyin cookie（从 social-monitor 转换）
    dy_cookie = DATA_DIR / 'cookies_douyin.txt'
    if dy_cookie.exists():
        candidates.append(str(dy_cookie))
    elif not dy_cookie.exists():
        # 尝试从 social-monitor 转换
        dy_src = list(Path(os.path.expanduser('~/social-monitor/social-auto-upload/cookies')).glob('douyin_*.json'))
        if dy_src:
            try:
                with open(dy_src[0]) as f:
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
                with open(dy_cookie, 'w') as f:
                    f.write('# Netscape HTTP Cookie File\n' + '\n'.join(netscape) + '\n')
                candidates.append(str(dy_cookie))
            except:
                pass
    return candidates if candidates else None


def download_video(url, output_path):
    """用 yt-dlp 下载视频（先尝试本机，抖音走 Playwright 路线）"""
    # 抖音特殊处理：用 Playwright 获取直链
    if 'douyin.com' in url:
        return download_douyin_video(url, output_path)
    
    cmd = ['yt-dlp', '-f', 'best[ext=mp4]/best', '-o', output_path]
    cookie_files = get_ytdlp_cookies()
    if cookie_files:
        for cf in cookie_files:
            cmd += ['--cookies', cf]
    cmd.append(url)
    try:
        subprocess.run(cmd, capture_output=True, timeout=600, check=True)
        p = Path(output_path)
        for f in p.parent.glob(p.stem + ".*"):
            return str(f)
        return output_path
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        # 本机失败，尝试 Windows 侧 yt-dlp
        return download_video_windows(url, output_path)


def download_video_windows(url, output_path):
    """通过 Windows 侧 yt-dlp 下载（继承 Chrome 登录态）"""
    win_out = str(Path(output_path).with_suffix(''))
    # 通过 cmd.exe 调用 Windows Python 的 yt-dlp
    cmd = [
        'cmd.exe', '/c', 'python', '-m', 'yt_dlp',
        '--cookies-from-browser', 'chrome',
        '-f', 'best[ext=mp4]/best',
        '-o', win_out,
        url
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=600)
        if result.returncode != 0:
            err = result.stderr.decode('gbk', errors='replace')[:500]
            raise RuntimeError(f"Windows 下载失败: {err}")
        # 查找实际输出文件
        out_dir = Path(output_path).parent
        base = Path(output_path).stem
        for f in out_dir.glob(base + ".*"):
            return str(f)
        # yt-dlp 在 Windows 上可能加了标题
        for f in sorted(out_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if f.suffix in ['.mp4', '.webm', '.mkv']:
                return str(f)
        return output_path
    except FileNotFoundError:
        raise RuntimeError("Windows 侧 yt-dlp 不可用，请确保已安装: pip install yt-dlp")


def download_douyin_video(url, output_path):
    """通过 cmd.exe → Windows Playwright 获取抖音视频直链并下载"""
    import shutil
    # 写一个临时的 Python 脚本在 Windows 侧执行
    page_url = url
    script = (
        'import asyncio, json, sys, os\n'
        'sys.path.insert(0, r"C:\\Users\\NINGMEI\\Desktop\\social-monitor")\n'
        'try:\n'
        '    from patchright.async_api import async_playwright\n'
        'except:\n'
        '    from playwright.async_api import async_playwright\n'
        '\n'
        'async def get_video():\n'
        '    cookie_file = r"C:\\Users\\NINGMEI\\Desktop\\social-monitor\\social-auto-upload\\cookies\\douyin_benxian1.json"\n'
        '    async with async_playwright() as p:\n'
        '        browser = await p.chromium.launch(headless=True)\n'
        '        context = await browser.new_context(storage_state=cookie_file)\n'
        '        page = await context.new_page()\n'
        f'        await page.goto("{page_url}", wait_until="domcontentloaded")\n'
        '        await page.wait_for_timeout(5000)\n'
        '        video_src = await page.evaluate("""() => {\n'
        '            const v = document.querySelector("video");\n'
        '            if (v && v.src) return v.src;\n'
        '            const s = document.querySelector("video source");\n'
        '            if (s && s.src) return s.src;\n'
        '            return "";\n'
        '        }""")\n'
        '        await browser.close()\n'
        '        return video_src\n'
        '\n'
        'src = asyncio.run(get_video())\n'
        'if src:\n'
        '    print(src, flush=True)\n'
        'else:\n'
        '    print("ERROR: no video source found", flush=True)\n'
        '    sys.exit(1)\n'
    )
    win_tmp = Path('/mnt/c/Users/NINGMEI/Desktop/social-monitor/tmp')
    win_tmp.mkdir(parents=True, exist_ok=True)
    script_path = win_tmp / f'dy_dl_{uuid.uuid4().hex[:8]}.py'
    with open(script_path, 'w') as f:
        f.write(script)
    
    try:
        result = subprocess.run(
            ['cmd.exe', '/c', 'python', str(script_path).replace('/mnt/c/', 'C:\\').replace('/', '\\')],
            capture_output=True, text=False, timeout=60
        )
        if result.returncode != 0:
            err = result.stderr.decode('gbk', errors='replace')[:300]
            raise RuntimeError(f"抖音获取视频源失败: {err}")
        
        video_url = result.stdout.decode('utf-8', errors='replace').strip()
        if not video_url or video_url.startswith('ERROR'):
            raise RuntimeError("未获取到抖音视频源")
        
        # 用 requests 或 urllib 下载
        import urllib.request
        req = urllib.request.Request(video_url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'https://www.douyin.com/',
        })
        with urllib.request.urlopen(req, timeout=300) as resp:
            with open(output_path, 'wb') as f:
                shutil.copyfileobj(resp, f)
        
        # 如果没扩展名，补充 .mp4
        if not Path(output_path).suffix:
            mp4_path = output_path + '.mp4'
            os.rename(output_path, mp4_path)
            return mp4_path
        return output_path
    finally:
        if script_path.exists():
            os.unlink(script_path)


# ── API ───────────────────────────────────────────

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/api/extract', methods=['POST'])
def api_extract():
    """异步提取文本：立即返回 task_id，后台下载+转写"""
    task_id = str(uuid.uuid4())[:8]
    task_dir = OUTPUT_DIR / task_id
    os.makedirs(task_dir, exist_ok=True)

    source = request.form.get('source', 'file')
    url = request.form.get('url', '')
    progress_path = task_dir / 'progress.json'

    def set_progress(msg, pct=0):
        with open(progress_path, 'w') as f:
            json.dump({'message': msg, 'percent': pct}, f)

    def run_task():
        try:
            set_progress('准备中...', 0)
            media_path = None
            if source == 'url':
                if not url:
                    set_progress('错误: 请输入链接', -1)
                    return
                temp_path = str(task_dir / 'download')
                set_progress('正在下载...', 10)
                dl_path = download_video(url, temp_path)
                media_path = dl_path
                src_label = f"链接: {url[:50]}"
                set_progress('下载完成，提取音频中...', 40)
            else:
                # 文件模式已由同步请求处理
                set_progress('处理中...', 20)
                return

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
        except Exception as e:
            set_progress(f'错误: {str(e)}', -1)

    if source == 'url':
        threading.Thread(target=run_task, daemon=True).start()
        return jsonify({'task_id': task_id, 'status': 'started'})
    else:
        # 文件模式保持同步（文件已上传，直接处理）
        try:
            file = request.files.get('file')
            if not file:
                return jsonify({'error': '请上传文件'}), 400
            ext = Path(file.filename).suffix or '.mp4'
            save_path = str(task_dir / f'input{ext}')
            file.save(save_path)
            set_progress('提取音频中...', 30)

            audio_exts = {'.mp3', '.wav', '.m4a', '.ogg', '.flac', '.aac'}
            if Path(save_path).suffix.lower() in audio_exts:
                audio_path = save_path
            else:
                audio_path = str(task_dir / 'audio.wav')
                extract_audio(save_path, audio_path)
                set_progress('音频提取完成，正在识别文字...', 60)

            segments = transcribe(audio_path)
            full_text = '\n'.join(s['text'] for s in segments)
            result = {
                'task_id': task_id,
                'source': f"文件: {file.filename}",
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
