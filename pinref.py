#!/usr/bin/env python3
"""pinref — скачивает Pinterest-пины и делает раскадровку для AI-агентов."""

import argparse
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys

PIN_ID_RE = re.compile(r"/pin/(\d+)")
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def og_meta_re(prop):
    return re.compile(rf'<meta\b[^>]*\bproperty="{prop}"[^>]*\bcontent="([^"]+)"'
                      rf'|<meta\b[^>]*\bcontent="([^"]+)"[^>]*\bproperty="{prop}"')


def check_deps():
    missing = [t for t in ("yt-dlp", "ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:
        print(f"Ошибка: не найдены {', '.join(missing)}")
        print("Установи: brew install yt-dlp ffmpeg")
        sys.exit(1)


def parse_args():
    p = argparse.ArgumentParser(description="Раскадровка Pinterest-пинов для AI-агентов")
    p.add_argument("inputs", nargs="+", help="URL пинов или путь к файлу со ссылками")
    p.add_argument("-o", "--output", default="./refs", help="Выходная папка (default: ./refs)")
    return p.parse_args()


def collect_urls(inputs):
    urls = []
    for item in inputs:
        if os.path.isfile(item):
            with open(item, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        urls.append(line)
        else:
            urls.append(item)
    return urls


def extract_pin_id(url):
    m = PIN_ID_RE.search(url)
    return m.group(1) if m else None


def resolve_short_url(url):
    """Развернуть pin.it короткую ссылку через редирект."""
    try:
        result = subprocess.run(
            ["curl", "-sIL", "-A", USER_AGENT,
             "-o", "/dev/null", "-w", "%{url_effective}", url],
            capture_output=True, timeout=30,
        )
        resolved = result.stdout.decode("utf-8", errors="replace").strip()
        return resolved or url
    except Exception:
        return url


def fetch_page_meta(url):
    """Достать og:title / og:description / og:image со страницы пина."""
    meta = {}
    try:
        result = subprocess.run(
            ["curl", "-sfL", "-A", USER_AGENT, url],
            capture_output=True, timeout=30,
        )
        if result.returncode != 0:
            return meta
        page = result.stdout.decode("utf-8", errors="replace")
        for prop in ("og:title", "og:description", "og:image"):
            m = og_meta_re(prop).search(page)
            if m:
                meta[prop] = html.unescape(m.group(1) or m.group(2))
    except Exception:
        pass
    return meta


def download_video(url, refdir):
    """Скачать видео через yt-dlp. Вернуть путь к файлу или None."""
    result = subprocess.run(
        ["yt-dlp", "-o", os.path.join(refdir, "source.%(ext)s"),
         "--no-playlist", "--quiet", url],
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    for ext in ("mp4", "m4v", "mov", "webm"):
        candidate = os.path.join(refdir, f"source.{ext}")
        if os.path.isfile(candidate):
            if ext != "mp4":
                normalized = os.path.join(refdir, "source.mp4")
                os.rename(candidate, normalized)
                return normalized
            return candidate
    return None


def download_image(img_url, refdir):
    """Скачать картинку пина (og:image) в image.jpg."""
    try:
        img_path = os.path.join(refdir, "image.jpg")
        subprocess.run(
            ["curl", "-sfL", "-A", USER_AGENT, "-o", img_path, img_url],
            check=True, timeout=60,
        )
        return img_path if os.path.isfile(img_path) else None
    except Exception:
        return None


def get_video_info(video_path):
    """Вернуть (duration_sec, width, height) через ffprobe."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", video_path],
        capture_output=True,
    )
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])
    width = height = 0
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            width = stream.get("width", 0)
            height = stream.get("height", 0)
            break
    return duration, width, height


def extract_frames(video_path, frames_dir, duration):
    """Раскадровка с fallback. Вернуть количество извлечённых кадров."""
    os.makedirs(frames_dir, exist_ok=True)

    # Всегда добавить первый кадр
    first_frame = os.path.join(frames_dir, "frame_000.png")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", "0",
         "-i", video_path, "-frames:v", "1", first_frame],
        check=True,
    )

    def run_scene(threshold):
        for f in os.listdir(frames_dir):
            if f != "frame_000.png":
                os.remove(os.path.join(frames_dir, f))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path,
             "-vf", f"select='gt(scene,{threshold})'", "-vsync", "vfr",
             os.path.join(frames_dir, "frame_%03d.png")],
            check=True,
        )
        return len([f for f in os.listdir(frames_dir) if f.endswith(".png")])

    def run_fps(rate):
        for f in os.listdir(frames_dir):
            if f != "frame_000.png":
                os.remove(os.path.join(frames_dir, f))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path,
             "-vf", f"fps={rate}",
             os.path.join(frames_dir, "frame_%03d.png")],
            check=True,
        )
        # fps-фильтр сам выдаёт кадр при t=0 — отдельно извлечённый первый кадр станет дублем
        if os.path.exists(first_frame):
            os.remove(first_frame)
        return len([f for f in os.listdir(frames_dir) if f.endswith(".png")])

    if duration > 60:
        print(f"  ⚠ Видео длиннее 60с ({duration:.1f}s) — используем fps=0.5")
        count = run_fps(0.5)
    else:
        count = run_scene(0.25)
        if count < 4:
            rate = 2 if duration <= 10 else 1
            count = run_fps(rate)
        elif count > 40:
            count = run_scene(0.4)

    # Переименовать в хронологическом порядке: frame_000 уже есть
    all_frames = sorted(f for f in os.listdir(frames_dir) if f.endswith(".png"))
    for i, fname in enumerate(all_frames):
        target = os.path.join(frames_dir, f"frame_{i:03d}.png")
        src = os.path.join(frames_dir, fname)
        if src != target:
            os.rename(src, target)

    return len(all_frames)


def make_contact_sheet(frames_dir, output_path):
    frames = sorted(f for f in os.listdir(frames_dir) if f.endswith(".png"))
    if not frames:
        return
    rows = math.ceil(len(frames) / 4)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-pattern_type", "glob", "-i", os.path.join(frames_dir, "*.png"),
         "-vf", f"scale=320:-1,tile=4x{rows}",
         output_path],
        check=True,
    )


def write_info(refdir, index, pin_id, url, pin_type, meta=None,
               duration=None, width=None, height=None, frame_count=None):
    meta = meta or {}
    if pin_type == "video":
        size_line = f"- Duration: {duration:.1f}s · {width}x{height} · {frame_count} frames extracted"
    else:
        size_line = "- Resolution: see image.jpg"

    title_line = f"\n- Title: {meta['og:title']}" if meta.get("og:title") else ""
    desc_block = ""
    if meta.get("og:description"):
        desc_block = f"\n## Pinterest description\n\n{meta['og:description']}\n"

    content = f"""# Reference {index:02d} — pin {pin_id}

- Pin: {url}{title_line}
- Type: {pin_type}
{size_line}
{desc_block}
## Notes for the design agent
<!-- опиши словами: тайминги, easing, что именно нравится -->
-
"""
    with open(os.path.join(refdir, "info.md"), "w", encoding="utf-8") as f:
        f.write(content)


def process_pin(url, index, output_dir):
    pin_id = extract_pin_id(url)
    if not pin_id and "pin.it/" in url:
        url = resolve_short_url(url)
        pin_id = extract_pin_id(url)
    if not pin_id:
        print(f"  ⚠ [{index}] Невалидный URL, пропускаем: {url}")
        return "skip", url, "невалидный URL"

    refdir = os.path.join(output_dir, f"{index:02d}-{pin_id}")
    if os.path.exists(refdir):
        shutil.rmtree(refdir)
    os.makedirs(refdir)

    meta = fetch_page_meta(url)
    video_path = download_video(url, refdir)

    if video_path:
        duration, width, height = get_video_info(video_path)
        frames_dir = os.path.join(refdir, "frames")
        frame_count = extract_frames(video_path, frames_dir, duration)
        contact_sheet = os.path.join(refdir, "contact-sheet.jpg")
        make_contact_sheet(frames_dir, contact_sheet)
        write_info(refdir, index, pin_id, url, "video", meta,
                   duration, width, height, frame_count)
        print(f"  [{index}] {pin_id} — video {duration:.1f}s → {frame_count} frames")
        return "ok", url, None
    else:
        img_url = meta.get("og:image")
        img_path = download_image(img_url, refdir) if img_url else None
        if img_path:
            write_info(refdir, index, pin_id, url, "image", meta)
            print(f"  [{index}] {pin_id} — image")
            return "ok", url, None
        else:
            shutil.rmtree(refdir)
            print(f"  [{index}] {pin_id} — FAILED (приватный/удалённый пин)")
            return "fail", url, "приватный или удалённый пин"


def main():
    check_deps()
    args = parse_args()

    urls = collect_urls(args.inputs)
    if not urls:
        print("Нет URL для обработки.")
        sys.exit(1)

    output_dir = os.path.abspath(args.output)
    os.makedirs(output_dir, exist_ok=True)

    print(f"pinref: обрабатываем {len(urls)} пин(а/ов) → {output_dir}\n")

    ok_count = 0
    failed = []
    skipped = []

    for i, url in enumerate(urls, start=1):
        print(f"[{i}/{len(urls)}] {url}")
        try:
            status, orig_url, reason = process_pin(url, i, output_dir)
        except Exception as e:
            print(f"  [{i}] FAILED ({e})")
            pin_id = extract_pin_id(url)
            if pin_id:
                shutil.rmtree(os.path.join(output_dir, f"{i:02d}-{pin_id}"),
                              ignore_errors=True)
            status, orig_url, reason = "fail", url, f"ошибка обработки: {e}"
        if status == "ok":
            ok_count += 1
        elif status == "fail":
            failed.append((orig_url, reason))
        else:
            skipped.append((orig_url, reason))

    print(f"\n✓ Готово: {ok_count}/{len(urls)} пинов → {output_dir}")
    if skipped:
        print(f"⚠ Пропущено ({len(skipped)}):")
        for u, r in skipped:
            print(f"  {u} — {r}")
    if failed:
        print(f"✗ Не удалось ({len(failed)}):")
        for u, r in failed:
            print(f"  {u} — {r}")


if __name__ == "__main__":
    main()
