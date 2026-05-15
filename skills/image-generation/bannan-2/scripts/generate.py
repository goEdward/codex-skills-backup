#!/usr/bin/env python3
import argparse
import base64
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import sys
import time
from urllib import error, parse, request

DISPLAY_NAME = "Bannan 2"
SLUG = "bannan-2"
MODEL = "gemini-3.1-flash-image-preview"
API_BASE = "https://www.kuaiaiapi.com/v1"
API_KEY = os.environ.get("KUAI_API_KEY", "")
REFERENCE_LIMIT = 4
SUPPORTED_ASPECT_RATIOS = (
    "1:1",
    "2:3",
    "3:2",
    "3:4",
    "4:3",
    "4:5",
    "5:4",
    "9:16",
    "16:9",
    "21:9",
    "1:4",
    "1:8",
    "4:1",
    "8:1",
)
SUPPORTED_ASPECT_RATIO_SET = set(SUPPORTED_ASPECT_RATIOS)
SUPPORTED_QUALITIES = {"1K", "2K", "4K"}
URL_RESULT_KEYS = {
    "url",
    "image_url",
    "imageurls",
    "image_urls",
    "file_url",
    "content_url",
    "download_url",
    "result_url",
}
OUTPUT_SIZE_CUES = (
    "aspect",
    "ratio",
    "resolution",
    "res",
    "size",
    "pixel",
    "px",
    "canvas",
    "output",
    "format",
    "比例",
    "画幅",
    "分辨率",
    "尺寸",
    "像素",
    "输出",
    "生成",
    "横屏",
    "竖屏",
    "方图",
    "长图",
)
OUTPUT_FORMAT_CUES = (
    "poster",
    "wallpaper",
    "cover",
    "banner",
    "thumbnail",
    "海报",
    "壁纸",
    "封面",
    "横幅",
    "缩略图",
)
RATIO_VALUE_RE = re.compile(r"^\s*(\d{1,5})\s*[:：]\s*(\d{1,5})\s*$")
X_SIZE_VALUE_RE = re.compile(r"^\s*(\d{1,5})\s*(?:x|X|×|\*)\s*(\d{1,5})\s*$")
PROMPT_RATIO_RE = re.compile(r"(?<![\w.])(\d{1,5})\s*[:：]\s*(\d{1,5})(?![\w.])")
PROMPT_X_SIZE_RE = re.compile(r"(?<![\w.])(\d{1,5})\s*(?:x|X|×|\*)\s*(\d{1,5})(?![\w.])")
PROMPT_QUALITY_RE = re.compile(r"(?<![\w.])(\d{1,3})\s*[kK]\b")
PROMPT_DPI_RE = re.compile(r"(?<![\w.])(\d{2,4})\s*(?:dpi|ppi)\b", re.IGNORECASE)
SUCCESS_STATES = {"success", "completed", "succeeded"}
RUNNING_STATES = {"submitted", "pending", "queued", "processing", "running", "in_progress"}
FAILURE_STATES = {"failed", "failure", "error", "cancelled", "canceled"}


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def notice(message):
    print(message, file=sys.stderr)


def read_prompt(args):
    if args.prompt and args.prompt_file:
        fail("Use --prompt or --prompt-file, not both.")
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
        if not prompt.strip():
            fail("Prompt file is empty. Reason: KUAI requires a non-empty prompt. Suggestion: add a concise image description.")
        return prompt
    if args.prompt:
        return args.prompt
    fail("Missing prompt. Use --prompt or --prompt-file.")


def supported_aspect_ratio_message():
    return ", ".join(SUPPORTED_ASPECT_RATIOS)


def simplify_ratio(width, height):
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def ratio_float(ratio):
    width_text, height_text = ratio.split(":", 1)
    return int(width_text) / int(height_text)


def nearest_supported_ratios(width, height, limit=3):
    target = width / height
    ranked = sorted(
        SUPPORTED_ASPECT_RATIOS,
        key=lambda ratio: abs(math.log(ratio_float(ratio) / target)),
    )
    return ranked[:limit]


def suggestion_for_ratio(width, height):
    simplified = simplify_ratio(width, height)
    if simplified in SUPPORTED_ASPECT_RATIO_SET:
        return simplified
    return " or ".join(nearest_supported_ratios(width, height))


def fail_unsupported_aspect_ratio(source, value, width, height):
    fail(
        f"{source} requests unsupported aspect ratio '{value}'. "
        f"Reason: {DISPLAY_NAME} supports only {supported_aspect_ratio_message()}. "
        f"Suggestion: use {suggestion_for_ratio(width, height)} or choose another model if '{value}' is required."
    )


def validate_aspect_ratio(value):
    size_match = X_SIZE_VALUE_RE.match(value or "")
    if size_match:
        width, height = int(size_match.group(1)), int(size_match.group(2))
        suggestion = suggestion_for_ratio(width, height)
        fail(
            f"--aspect-ratio received '{value}', which looks like dimensions or x-style notation. "
            f"Reason: {DISPLAY_NAME} accepts documented W:H aspect ratios, not pixel sizes. "
            f"Suggestion: use --aspect-ratio {suggestion} with --quality 1K, 2K, or 4K; exact pixel output cannot be guaranteed."
        )

    match = RATIO_VALUE_RE.match(value or "")
    if not match:
        fail(
            f"Invalid --aspect-ratio '{value}'. Reason: expected W:H, for example 16:9. "
            f"Suggestion: choose one of {supported_aspect_ratio_message()}."
        )
    width, height = int(match.group(1)), int(match.group(2))
    if width <= 0 or height <= 0:
        fail(f"Invalid --aspect-ratio '{value}'. Reason: width and height must be positive.")

    normalized = f"{width}:{height}"
    if normalized in SUPPORTED_ASPECT_RATIO_SET:
        return normalized

    simplified = simplify_ratio(width, height)
    if simplified in SUPPORTED_ASPECT_RATIO_SET:
        fail(
            f"Unsupported --aspect-ratio '{value}'. "
            f"Reason: KUAI documents '{simplified}' rather than the equivalent '{normalized}'. "
            f"Suggestion: pass --aspect-ratio {simplified}."
        )
    fail_unsupported_aspect_ratio("--aspect-ratio", normalized, width, height)


def validate_quality(value):
    normalized = (value or "").strip().upper()
    if normalized in SUPPORTED_QUALITIES:
        return normalized
    fail(
        f"Unsupported --quality '{value}'. Reason: {DISPLAY_NAME} supports only 1K, 2K, or 4K. "
        "Suggestion: use --quality 2K for the default or --quality 4K for the highest available tier."
    )


def prompt_window(prompt, start, end, radius=48):
    return prompt[max(0, start - radius):min(len(prompt), end + radius)].lower()


def has_output_size_cue(text):
    return any(cue in text for cue in OUTPUT_SIZE_CUES)


def has_output_format_cue(text):
    return any(cue in text for cue in OUTPUT_FORMAT_CUES)


def at_prompt_edge(prompt, start, end):
    punctuation = " \t\r\n,.;:()[]{}\"'，。；：、（）【】《》-_/|"
    return not prompt[:start].strip(punctuation) or not prompt[end:].strip(punctuation)


def looks_like_output_size_request(prompt, start, end, width, height):
    window = prompt_window(prompt, start, end)
    if has_output_size_cue(window) or at_prompt_edge(prompt, start, end):
        return True
    if not has_output_format_cue(window):
        return False
    if max(width, height) >= 256:
        return True
    normalized = f"{width}:{height}"
    return normalized in SUPPORTED_ASPECT_RATIO_SET or simplify_ratio(width, height) in SUPPORTED_ASPECT_RATIO_SET


def looks_like_output_quality_request(prompt, start, end):
    window = prompt_window(prompt, start, end)
    return has_output_size_cue(window) or has_output_format_cue(window) or at_prompt_edge(prompt, start, end)


def validate_prompt_aspect_request(prompt, raw_value, width, height, aspect_ratio, source):
    normalized = f"{width}:{height}"
    if normalized in SUPPORTED_ASPECT_RATIO_SET:
        requested = normalized
    else:
        simplified = simplify_ratio(width, height)
        if simplified in SUPPORTED_ASPECT_RATIO_SET:
            requested = simplified
        else:
            fail_unsupported_aspect_ratio(source, raw_value, width, height)
    if requested != aspect_ratio:
        fail(
            f"{source} requests aspect ratio '{raw_value}', but --aspect-ratio is '{aspect_ratio}'. "
            "Reason: conflicting output shape requirements would make the request unreliable. "
            f"Suggestion: pass --aspect-ratio {requested} or remove the ratio request from the prompt."
        )


def validate_prompt_constraints(prompt, aspect_ratio, quality):
    if not prompt.strip():
        fail("Prompt is empty. Reason: KUAI requires a non-empty prompt. Suggestion: add a concise image description.")

    for match in PROMPT_X_SIZE_RE.finditer(prompt):
        width, height = int(match.group(1)), int(match.group(2))
        if not looks_like_output_size_request(prompt, match.start(), match.end(), width, height):
            continue
        raw_value = match.group(0)
        if width > 32 or height > 32:
            suggestion = suggestion_for_ratio(width, height)
            fail(
                f"Prompt requests exact pixel dimensions '{raw_value}'. "
                f"Reason: {DISPLAY_NAME} only accepts aspect ratios plus quality tiers (1K, 2K, 4K), "
                "so exact pixel output cannot be guaranteed. "
                f"Suggestion: use --aspect-ratio {suggestion} with an appropriate --quality value, "
                "and remove the exact pixel size from the prompt."
            )
        validate_prompt_aspect_request(prompt, raw_value.replace("×", "x"), width, height, aspect_ratio, "Prompt")

    for match in PROMPT_RATIO_RE.finditer(prompt):
        width, height = int(match.group(1)), int(match.group(2))
        if not looks_like_output_size_request(prompt, match.start(), match.end(), width, height):
            continue
        validate_prompt_aspect_request(
            prompt,
            match.group(0),
            width,
            height,
            aspect_ratio,
            "Prompt",
        )

    for match in PROMPT_QUALITY_RE.finditer(prompt):
        if not looks_like_output_quality_request(prompt, match.start(), match.end()):
            continue
        requested = f"{int(match.group(1))}K"
        if requested not in SUPPORTED_QUALITIES:
            fail(
                f"Prompt requests '{match.group(0)}' output. "
                f"Reason: {DISPLAY_NAME} supports only 1K, 2K, or 4K quality tiers. "
                "Suggestion: use --quality 4K for the highest available tier, or remove the unsupported resolution request."
            )
        if requested != quality:
            fail(
                f"Prompt requests '{requested}', but --quality is '{quality}'. "
                "Reason: conflicting output quality requirements would make the request unreliable. "
                f"Suggestion: pass --quality {requested} or remove the quality request from the prompt."
            )

    for match in PROMPT_DPI_RE.finditer(prompt):
        fail(
            f"Prompt requests '{match.group(0)}'. "
            f"Reason: {DISPLAY_NAME} cannot guarantee DPI/PPI metadata or print density. "
            "Suggestion: specify aspect ratio and quality tier instead, then set DPI in a dedicated image editor if needed."
        )


def output_path(args, index=None):
    if args.out:
        path = Path(args.out)
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = Path("output") / "imagegen" / f"{SLUG}-{stamp}.png"
    if path.suffix == "":
        path = path.with_suffix(".png")
    if index is not None and args.n > 1:
        path = path.with_name(f"{path.stem}-{index + 1}{path.suffix}")
    return path


def ensure_writable(path, force):
    if path.exists() and not force:
        fail(f"Output already exists: {path} (use --force to overwrite)")
    path.parent.mkdir(parents=True, exist_ok=True)


def data_url(path):
    image_path = Path(path)
    if not image_path.is_file():
        fail(f"Reference image not found: {path}")
    mime = mimetypes.guess_type(str(image_path))[0]
    if not mime or not mime.startswith("image/"):
        fail(f"Reference file is not a recognized image: {path}. Suggestion: use PNG, JPEG, or WebP.")
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def http_json(method, url, payload=None):
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Accept": "application/json",
        "User-Agent": "curl/8.7.1",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    current_url = url
    for _ in range(5):
        req = request.Request(current_url, data=data, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=90) as resp:
                body = resp.read()
                if not body:
                    return {}
                return json.loads(body.decode("utf-8"))
        except error.HTTPError as exc:
            location = exc.headers.get("Location")
            if exc.code in {301, 302, 303, 307, 308} and location:
                current_url = parse.urljoin(current_url, location)
                continue
            body = exc.read().decode("utf-8", "replace")
            fail(f"KUAI HTTP {exc.code}: {body[:1000]}")
        except error.URLError as exc:
            fail(f"KUAI request failed: {exc}")
        except json.JSONDecodeError as exc:
            fail(f"KUAI returned invalid JSON: {exc}")
    fail("KUAI returned too many redirects.")


def http_bytes(url):
    headers = {"Accept": "*/*"}
    headers["User-Agent"] = "curl/8.7.1"
    host = parse.urlparse(url).netloc
    if host == "www.kuaiaiapi.com":
        headers["Authorization"] = f"Bearer {API_KEY}"
    req = request.Request(url, headers=headers, method="GET")
    try:
        with request.urlopen(req, timeout=180) as resp:
            return resp.headers, resp.read()
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        fail(f"Download HTTP {exc.code}: {body[:1000]}")
    except error.URLError as exc:
        fail(f"Download failed: {exc}")


def find_first(obj, keys):
    if isinstance(obj, dict):
        for key in keys:
            value = obj.get(key)
            if value:
                return value
        for value in obj.values():
            found = find_first(value, keys)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_first(value, keys)
            if found:
                return found
    return None


def find_urls(obj):
    urls = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() in URL_RESULT_KEYS:
                urls.extend(collect_url_values(value))
            else:
                urls.extend(find_urls(value))
    elif isinstance(obj, list):
        for value in obj:
            urls.extend(find_urls(value))
    return urls


def is_downloadable_reference(value):
    return isinstance(value, str) and value.startswith(("http://", "https://", "data:image/", "/"))


def collect_url_values(value):
    if is_downloadable_reference(value):
        return [value]
    if isinstance(value, list):
        urls = []
        for item in value:
            urls.extend(collect_url_values(item))
        return urls
    return []


def absolute_url(value):
    return parse.urljoin(API_BASE + "/", value)


def task_id_from(response):
    task_id = find_first(response, ("task_id", "taskId", "id"))
    if not task_id:
        fail(f"KUAI response did not include a task id: {json.dumps(response, ensure_ascii=False)[:1000]}")
    return str(task_id)


def poll_task(task_id, interval, timeout):
    deadline = time.time() + timeout
    status_url = f"{API_BASE}/images/tasks/{parse.quote(task_id)}"
    last = {}
    while time.time() < deadline:
        last = http_json("GET", status_url)
        status = str(find_first(last, {"status"}) or "").lower()
        progress = find_first(last, {"progress"})
        notice(f"{DISPLAY_NAME} task {task_id}: {status or 'unknown'}" + (f" ({progress}%)" if progress is not None else ""))
        if status in SUCCESS_STATES:
            return last
        if status in FAILURE_STATES:
            fail(f"KUAI task failed: {json.dumps(last, ensure_ascii=False)[:1000]}")
        time.sleep(interval)
    fail(f"Timed out waiting for KUAI task {task_id}. Last response: {json.dumps(last, ensure_ascii=False)[:1000]}")


def write_result_from_json(obj, path):
    b64_value = find_first(obj, {"b64_json", "base64", "image_base64"})
    if isinstance(b64_value, str) and b64_value:
        if "," in b64_value and b64_value.startswith("data:"):
            b64_value = b64_value.split(",", 1)[1]
        path.write_bytes(base64.b64decode(b64_value))
        return True
    urls = find_urls(obj)
    if urls:
        download_to_file(absolute_url(urls[0]), path)
        return True
    return False


def download_to_file(url, path):
    if write_data_url(url, path):
        return
    headers, body = http_bytes(url)
    content_type = headers.get("Content-Type", "")
    stripped = body.lstrip()
    if "json" in content_type or stripped.startswith(b"{") or stripped.startswith(b"["):
        try:
            obj = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            obj = None
        if obj is not None and write_result_from_json(obj, path):
            return
        fail(f"Download endpoint returned JSON without an image result: {body[:1000].decode('utf-8', 'replace')}")
    path.write_bytes(body)


def write_data_url(value, path):
    if not isinstance(value, str) or not value.startswith("data:"):
        return False
    if "," not in value:
        fail("Invalid data URL image result.")
    header, data = value.split(",", 1)
    if ";base64" in header:
        path.write_bytes(base64.b64decode(data))
    else:
        path.write_bytes(parse.unquote_to_bytes(data))
    return True


def download_task_result(task_id, index, task_response, path):
    ensure_writable(path, args_force)
    urls = find_urls(task_response)
    if urls and index < len(urls):
        download_to_file(absolute_url(urls[index]), path)
    else:
        content_url = f"{API_BASE}/images/tasks/{parse.quote(task_id)}/content?index={index}"
        download_to_file(content_url, path)
    print(f"Wrote {path}")


def main():
    parser = argparse.ArgumentParser(description=f"Generate or edit images with {DISPLAY_NAME} through KUAI.")
    parser.add_argument("--prompt")
    parser.add_argument("--prompt-file")
    parser.add_argument("--aspect-ratio", "--size", dest="aspect_ratio", default="1:1")
    parser.add_argument("--quality", default="2K")
    parser.add_argument("--n", type=int, default=1)
    parser.add_argument("--image", action="append", default=[])
    parser.add_argument("--out")
    parser.add_argument("--poll-interval", type=float, default=10.0)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.n not in {1, 2, 4}:
        fail("--n must be one of 1, 2, or 4.")
    if len(args.image) > REFERENCE_LIMIT:
        fail(f"{DISPLAY_NAME} supports at most {REFERENCE_LIMIT} reference images.")
    if args.poll_interval <= 0:
        fail("--poll-interval must be greater than 0.")
    if args.timeout <= 0:
        fail("--timeout must be greater than 0.")

    prompt = read_prompt(args)
    args.aspect_ratio = validate_aspect_ratio(args.aspect_ratio)
    args.quality = validate_quality(args.quality)
    validate_prompt_constraints(prompt, args.aspect_ratio, args.quality)
    refs = [data_url(path) for path in args.image]
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "size": args.aspect_ratio,
        "quality": args.quality,
        "n": args.n,
    }
    if args.quality == "4K":
        payload["extra_body"] = {
            "google": {
                "image_config": {
                    "aspect_ratio": args.aspect_ratio,
                    "image_size": "4K",
                }
            }
        }
    if refs:
        payload["image"] = refs[0] if len(refs) == 1 else refs

    outputs = [str(output_path(args, i if args.n > 1 else None)) for i in range(args.n)]
    if args.dry_run:
        print(json.dumps({
            "endpoint": f"{API_BASE}/images/generations/async",
            "payload": {**payload, "image": f"{len(refs)} reference image(s)" if refs else None},
            "outputs": outputs,
        }, ensure_ascii=False, indent=2))
        return

    global args_force
    args_force = args.force
    for path in outputs:
        ensure_writable(Path(path), args.force)

    notice(f"Creating {DISPLAY_NAME} async image task.")
    created = http_json("POST", f"{API_BASE}/images/generations/async", payload)
    task_id = task_id_from(created)
    task_response = poll_task(task_id, args.poll_interval, args.timeout)
    for i, path in enumerate(outputs):
        download_task_result(task_id, i, task_response, Path(path))


if __name__ == "__main__":
    args_force = False
    main()
