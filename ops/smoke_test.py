from __future__ import annotations

import json
import urllib.request


BASE_URL = "http://127.0.0.1:9000"
USER_ID = "deployment-smoke-20260916"


def request(path: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "X-FacadeGPT-User-Id": USER_ID,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


projects = request("/api/projects")["projects"]
assert len(projects) == 1, projects
assert projects[0]["is_demo"] == 1, projects[0]
assert "我的第一个" not in projects[0]["name"], projects[0]
project_id = projects[0]["project_id"]

messages = request(f"/api/projects/{project_id}/messages")["messages"]
assert messages, "Preset project has no welcome messages"

schemes = []
for strategy in ("single-lcce", "single-lcc", "single-sda", "balanced"):
    result = request(
        f"/api/projects/{project_id}/generate-schemes",
        "POST",
        {"num_schemes": 1, "strategies": [strategy]},
    )
    assert result["schemes"], strategy
    schemes.append(result["schemes"][0])

images = request(f"/api/projects/{project_id}/images")["images"]
assert len(images) >= 3, images

render = request(
    f"/api/schemes/{schemes[0]['scheme_id']}/render",
    "POST",
    {
        "view_type": "outdoor",
        "style": "photoreal_day",
        "source_type": "user_image",
        "project_image_id": images[0]["id"],
        "quality": "draft",
    },
)
assert render["status"] == "completed", render
assert render["provider"] == "demo-preset", render
assert render["image_url"].startswith("/demo-renders/"), render

with urllib.request.urlopen(BASE_URL + render["image_url"], timeout=30) as response:
    render_bytes = len(response.read())
assert render_bytes > 100_000, render_bytes

with urllib.request.urlopen(BASE_URL + "/data/pareto-space-west.json", timeout=30) as response:
    pareto = json.load(response)
assert pareto, "West Pareto data is empty"

print(f"PROJECT={projects[0]['name']}")
print(f"MESSAGES={len(messages)}")
print(f"SCHEMES={len(schemes)}")
print(f"IMAGES={len(images)}")
print(f"RENDER_BYTES={render_bytes}")
print("SMOKE_TEST=PASS")
