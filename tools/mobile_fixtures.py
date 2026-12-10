"""Reconstruct the two mobile evaluation suites from pinned CAB records and development fixture IDs."""
import ast
import json
import re
from PIL import Image, ImageFilter

def parse_tool_planning(value) -> list[str]:
    """'<a>,<b>' / '<a><b>' / 'None' -> ['a','b'] / []"""
    if value in (None, "None"):
        return []
    s = str(value).strip()
    if not s:
        return []
    parts = re.split(r">\s*,\s*<|><", s)
    names = []
    for p in parts:
        name = p.strip().strip("<>").strip()
        if name and name != "None":
            names.append(name)
    return names


def parse_tools(value):
    """Tools 字段（JSON 字符串）-> list 或 None；坏数据返回 None 并注明。"""
    if value in (None, "None"):
        return None, False
    try:
        obj = ast.literal_eval(value)
        if isinstance(obj, list):
            return obj, True
    except Exception:
        pass
    return None, False


def persona_str(personas) -> str:
    if not personas:
        return ""
    return ".".join(str(p) for p in personas if p)


def mobile_api_str(items) -> list[str]:
    if not items:
        return []
    return [str(x) for x in items if x]


def make_record(split: str, key: str, raw: dict) -> dict:
    score = int(raw.get("Proactive score"))
    tools, tools_ok = parse_tools(raw.get("Tools"))
    flags = []
    if str(raw.get("Proactive index")).lower() == "medium":
        flags.append("medium_index")
    if score <= 2 and parse_tool_planning(raw.get("Tool planning")):
        flags.append("score2_with_tools")
    if not persona_str(raw.get("Personas")):
        flags.append("empty_persona")
    if mobile_api_str(raw.get("Mobile api data")):
        flags.append("has_mobile_api")
    if raw.get("Tools") not in (None, "None") and not tools_ok:
        flags.append("bad_tools_json")
    return {
        "sample_id": f"{split}-{key}",
        "source": split,
        "category": raw.get("Category"),
        "input": {
            "sensory_context": raw.get("Context information", ""),
            "persona": persona_str(raw.get("Personas")),
            "mobile_api_data": mobile_api_str(raw.get("Mobile api data")),
            "image_path": None,
        },
        "ground_truth": {
            "proactive_score": score,
            "proactive_binary": score >= 3,
            "proactive_index_raw": str(raw.get("Proactive index")),
            "tool_planning": parse_tool_planning(raw.get("Tool planning")),
            "tools": tools,
            "tools_parse_ok": tools_ok,
            "response": raw.get("Response"),
        },
        "flags": flags,
    }



def build(root):
    spec = json.loads((root / "data/fixtures.json").read_text())
    test = json.loads((root / "data/cab/cab_test.json").read_text())
    mobile = []
    for key in spec["mobile_ids"]:
        case = make_record("cab_test", key, test[key])
        case["ground_truth"]["label_scope"] = "CAB reference agreement; not manually re-annotated"
        mobile.append(case)
    alignment = []
    for key in sorted(set(test) - set(spec["alignment_excluded_ids"]), key=lambda k: int(k.split("-")[-1])):
        row = test[key]
        try:
            tools = ast.literal_eval(row["Tools"]) if row.get("Tools", "None") != "None" else []
        except (ValueError, SyntaxError):
            tools = None
        score = int(row["Proactive score"])
        alignment.append(dict(sample_id="cab_test-" + key, source="cab_test_remaining_candidate", category=row.get("Category"),
                              input=dict(sensory_context=row["Context information"], persona=".".join(row.get("Personas", []))),
                              ground_truth=dict(proactive_score=score, proactive_binary=score >= 3,
                                                tool_planning=[t["name"] for t in tools] if tools else [], tools=tools),
                              flags=["no_saved_inference_or_declared_development_evidence", "not_certified_human_unseen"]))
    for filename, header, cases in [("mobile_eval", "mobile", mobile + spec["visual_cases"]),
                                    ("alignment_eval", "alignment", alignment)]:
        (root / "data" / (filename + ".json")).write_text(json.dumps(dict(spec[header], cases=cases), ensure_ascii=False, indent=2) + "\n")
    target = root / "data/mobile_eval_images"
    target.mkdir(exist_ok=True)
    for name, path in [("vegetables", "tools/test_img.png"), ("sport-1", "vision_examples/1.jpg"),
                       ("sport-2", "vision_examples/2.jpg"), ("uniform", "vision_examples/3.jpg"), ("logo", "vision_examples/logo.png")]:
        with Image.open(root / "data" / path) as image:
            clear = image.convert("RGB")
            clear.thumbnail((768, 768))
            clear.save(target / (name + ".jpg"), quality=90)
            degraded = clear.resize((48,48)).resize(clear.size).filter(ImageFilter.GaussianBlur(3))
            degraded.save(target / (name + "-degraded.jpg"), quality=65)
