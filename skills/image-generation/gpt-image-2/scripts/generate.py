#!/usr/bin/env python3
import argparse
import base64
import json
import mimetypes
import os
from pathlib import Path
import secrets
import sys
import time
from urllib import error, parse, request

DISPLAY_NAME = "GPT-Image-2"
SLUG = "gpt-image-2"
MODEL = "gpt-image-2"
API_BASE = "https://www.kuaiaiapi.com/v1"
API_KEY = os.environ.get("KUAI_API_KEY", "")
REFERENCE_LIMIT = 14
SUCCESS_STATES = {"success", "completed", "succeeded"}
RUNNING_STATES = {"submitted", "pending", "queued", "processing", "running", "in_progress"}
FAILURE_STATES = {"failed", "failure", "error", "cancelled", "canceled"}
DEFAULT_SIZE = "2048x2048"
MIN_PIXELS = 655360
MAX_PIXELS = 8294400
MAX_SIDE = 3840
MAX_ASPECT_RATIO = 3
SUPPORTED_RATIO_SIZES = {
    "1:1": "2880x2880",
    "3:2": "3504x2336",
    "2:3": "2336x3504",
    "16:9": "3840x2160",
    "4:3": "3264x2448",
    "3:4": "2448x3264",
    "9:16": "2160x3840",
    "21:9": "3696x1584",
    "9:21": "1584x3696",
    "3:1": "3840x1280",
    "1:3": "1280x3840",
    "2:1": "3840x1920",
    "1:2": "1920x3840",
}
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


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def notice(message):
    print(message, file=sys.stderr)


def read_prompt(args):
    if args.prompt and args.prompt_file:
        fail("Use --prompt or --prompt-file, not both.")
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8")
    if args.prompt:
        return args.prompt
    fail("Missing prompt. Use --prompt or --prompt-file.")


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


def parse_size(value):
    try:
        width_text, height_text = value.lower().split("x", 1)
        width = int(width_text)
        height = int(height_text)
    except ValueError:
        fail(f"Invalid size '{value}'. Use WIDTHxHEIGHT, for example {DEFAULT_SIZE}.")
    if width <= 0 or height <= 0:
        fail(f"Invalid size '{value}'. Width and height must be positive.")
    return width, height


def supported_size_message():
    presets = ", ".join(f"{ratio}={size}" for ratio, size in SUPPORTED_RATIO_SIZES.items())
    return (
        "Supported GPT Image-2 sizes must be WIDTHxHEIGHT with: "
        f"max side <= {MAX_SIDE}, width and height divisible by 16, "
        f"aspect ratio <= {MAX_ASPECT_RATIO}:1, and total pixels between "
        f"{MIN_PIXELS} and {MAX_PIXELS}. Project ratio presets: {presets}. "
        f"Default: {DEFAULT_SIZE}."
    )


def validate_size(size):
    width, height = parse_size(size)
    reasons = []
    if max(width, height) > MAX_SIDE:
        reasons.append(f"max side is {max(width, height)}, must be <= {MAX_SIDE}")
    if width % 16 != 0 or height % 16 != 0:
        reasons.append("width and height must both be divisible by 16")
    aspect_ratio = max(width, height) / min(width, height)
    if aspect_ratio > MAX_ASPECT_RATIO:
        reasons.append(f"aspect ratio is {aspect_ratio:.2f}:1, must be <= {MAX_ASPECT_RATIO}:1")
    pixels = width * height
    if pixels < MIN_PIXELS or pixels > MAX_PIXELS:
        reasons.append(f"total pixels are {pixels}, must be between {MIN_PIXELS} and {MAX_PIXELS}")
    if reasons:
        fail(f"Unsupported size '{size}': {'; '.join(reasons)}. {supported_size_message()}")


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


def multipart_request(url, fields, file_fields):
    boundary = "----codex-kuai-" + secrets.token_hex(16)
    chunks = []
    for name, value in fields:
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            str(value).encode("utf-8"),
            b"\r\n",
        ])
    for name, file_path in file_fields:
        path = Path(file_path)
        if not path.is_file():
            fail(f"File not found: {file_path}")
        mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"; filename="{path.name}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            path.read_bytes(),
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Accept": "application/json",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "curl/8.7.1",
    }
    current_url = url
    for _ in range(5):
        req = request.Request(current_url, data=body, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=180) as resp:
                data = resp.read()
                return json.loads(data.decode("utf-8"))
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


def absolute_url(value):
    return parse.urljoin(API_BASE + "/", value)


def task_id_from(response):
    task_id = find_first(response, ("task_id", "taskId", "id"))
    if not task_id:
        fail(f"KUAI response did not include a task id: {json.dumps(response, ensure_ascii=False)[:1000]}")
    return str(task_id)


def next_poll_interval(started_at, fixed_interval, initial_interval, later_interval, switch_after):
    if fixed_interval is not None:
        return fixed_interval
    elapsed = time.time() - started_at
    return initial_interval if elapsed < switch_after else later_interval


def poll_task(task_id, args):
    started_at = time.time()
    deadline = started_at + args.timeout
    status_url = f"{API_BASE}/images/tasks/{parse.quote(task_id)}"
    last = {}
    while time.time() < deadline:
        last = http_json("GET", status_url)
        status = str(find_first(last, {"status"}) or "").lower()
        progress = find_first(last, {"progress"})
        notice(f"{DISPLAY_NAME} task {task_id}: {status or 'unknown'}" + (f" ({progress}%)" if progress is not None else ""))
        if find_urls(last):
            notice(f"{DISPLAY_NAME} task {task_id}: downloadable result found in task response.")
            return last
        if status in SUCCESS_STATES:
            return last
        if status in FAILURE_STATES:
            fail(f"KUAI task failed: {json.dumps(last, ensure_ascii=False)[:1000]}")
        interval = next_poll_interval(
            started_at,
            args.poll_interval,
            args.initial_poll_interval,
            args.later_poll_interval,
            args.poll_switch_after,
        )
        time.sleep(min(interval, max(0.0, deadline - time.time())))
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


def download_task_result(task_id, index, task_response, path):
    ensure_writable(path, args_force)
    urls = find_urls(task_response)
    if urls and index < len(urls):
        download_to_file(absolute_url(urls[index]), path)
    else:
        content_url = f"{API_BASE}/images/tasks/{parse.quote(task_id)}/content?index={index}"
        download_to_file(content_url, path)
    print(f"Wrote {path}")


def create_task(args, prompt):
    endpoint = f"{API_BASE}/images/generations/async"
    if args.image or args.mask:
        fields = [
            ("model", MODEL),
            ("prompt", prompt),
            ("size", args.size),
            ("quality", args.quality),
            ("response_format", "url"),
        ]
        file_fields = []
        if len(args.image) == 1:
            file_fields.append(("image", args.image[0]))
        else:
            file_fields.extend(("image[]", path) for path in args.image)
        if args.mask:
            file_fields.append(("mask", args.mask))
        return multipart_request(endpoint, fields, file_fields)
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "size": args.size,
        "quality": args.quality,
        "n": args.n,
        "response_format": "url",
    }
    return http_json("POST", endpoint, payload)


def main():
    parser = argparse.ArgumentParser(description=f"Generate or edit images with {DISPLAY_NAME} through KUAI.")
    parser.add_argument("--prompt")
    parser.add_argument("--prompt-file")
    parser.add_argument("--size", default=DEFAULT_SIZE)
    parser.add_argument("--quality", default="high", choices=["low", "medium", "high", "auto"])
    parser.add_argument("--n", type=int, default=1)
    parser.add_argument("--image", action="append", default=[])
    parser.add_argument("--mask")
    parser.add_argument("--out")
    parser.add_argument("--poll-interval", type=float, default=None, help="Use a fixed polling interval in seconds.")
    parser.add_argument("--initial-poll-interval", type=float, default=20.0)
    parser.add_argument("--later-poll-interval", type=float, default=10.0)
    parser.add_argument("--poll-switch-after", type=float, default=60.0)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.n < 1 or args.n > 10:
        fail("--n must be between 1 and 10.")
    if len(args.image) > REFERENCE_LIMIT:
        fail(f"{DISPLAY_NAME} supports at most {REFERENCE_LIMIT} reference images.")
    if args.mask and not args.image:
        fail("--mask requires at least one --image.")

    prompt = read_prompt(args)
    validate_size(args.size)
    output_count = args.n
    outputs = [str(output_path(args, i if output_count > 1 else None)) for i in range(output_count)]
    if args.dry_run:
        mode = "multipart/form-data" if args.image or args.mask else "application/json"
        sent_n = None if mode == "multipart/form-data" else args.n
        print(json.dumps({
            "endpoint": f"{API_BASE}/images/generations/async",
            "mode": mode,
            "payload": {
                "model": MODEL,
                "prompt": prompt,
                "size": args.size,
                "quality": args.quality,
                "n": sent_n,
                "response_format": "url",
                "reference_images": len(args.image),
                "mask": bool(args.mask),
            },
            "outputs": outputs,
        }, ensure_ascii=False, indent=2))
        return

    global args_force
    args_force = args.force
    for path in outputs:
        ensure_writable(Path(path), args.force)

    tasks = []
    task_runs = args.n if args.image or args.mask else 1
    for run_index in range(task_runs):
        notice(f"Creating {DISPLAY_NAME} async image task" + (f" {run_index + 1}/{task_runs}" if task_runs > 1 else "") + ".")
        created = create_task(args, prompt)
        task_id = task_id_from(created)
        task_response = poll_task(task_id, args)
        tasks.append((task_id, task_response))

    if args.image or args.mask:
        for i, (task_id, task_response) in enumerate(tasks):
            download_task_result(task_id, 0, task_response, Path(outputs[i]))
    else:
        task_id, task_response = tasks[0]
        for i, path in enumerate(outputs):
            download_task_result(task_id, i, task_response, Path(path))


if __name__ == "__main__":
    args_force = False
    main()
