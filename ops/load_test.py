from __future__ import annotations

import json
import re
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed


BASE_URL = "https://facadegpt-scd.site"
CLIENTS = 20
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def timed_request(path: str, user_id: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "X-FacadeGPT-User-Id": user_id},
    )
    started = time.perf_counter()
    with opener.open(req, timeout=90) as response:
        body = response.read()
    return time.perf_counter() - started, body


def run_phase(name: str, work):
    durations = []
    errors = []
    with ThreadPoolExecutor(max_workers=CLIENTS) as executor:
        futures = [executor.submit(work, index) for index in range(CLIENTS)]
        for future in as_completed(futures):
            try:
                durations.append(future.result())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
    ordered = sorted(durations)
    p95 = ordered[max(0, int(len(ordered) * 0.95) - 1)] if ordered else 0
    print(
        f"{name}: ok={len(durations)}/{CLIENTS} errors={len(errors)} "
        f"avg={statistics.mean(durations):.2f}s p95={p95:.2f}s max={max(durations, default=0):.2f}s"
    )
    for error in errors[:3]:
        print(f"  {error}")
    assert not errors, f"{name} failed"


project_ids: dict[int, str] = {}


def seed_workspace(index: int) -> float:
    duration, body = timed_request("/api/projects", f"load-test-{index:02d}")
    projects = json.loads(body)["projects"]
    assert len(projects) == 1 and projects[0]["is_demo"] == 1
    project_ids[index] = projects[0]["project_id"]
    return duration


def generate_balanced(index: int) -> float:
    duration, body = timed_request(
        f"/api/projects/{project_ids[index]}/generate-schemes",
        f"load-test-{index:02d}",
        "POST",
        {"num_schemes": 1, "strategies": ["balanced"]},
    )
    assert json.loads(body)["schemes"]
    return duration


def load_javascript(index: int) -> float:
    _, index_html = timed_request("/", f"load-test-{index:02d}")
    match = re.search(rb'src="([^"]+\.js)"', index_html)
    assert match
    duration, body = timed_request(match.group(1).decode(), f"load-test-{index:02d}")
    assert len(body) > 1_000_000
    return duration


def load_demo_image(index: int) -> float:
    duration, body = timed_request(
        "/demo-renders/guangzhou-west-balanced-elevation.png",
        f"load-test-{index:02d}",
    )
    assert len(body) > 100_000
    return duration


run_phase("workspace", seed_workspace)
run_phase("generate", generate_balanced)
run_phase("javascript", load_javascript)
run_phase("demo_image", load_demo_image)
print("LOAD_TEST=PASS")
