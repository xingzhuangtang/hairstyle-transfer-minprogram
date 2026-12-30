#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HAIR_REVIEW_V1 发型描述三方会审。

背景：发型库点选时参考图由百炼文生图按描述生成并按发型名永久缓存，
首图生成错（如平头生成成锅盖头、板寸偏栗子头）会被缓存放大。
本模块做三方会审，词典是标准答案：
  ① 词典规则解析：易混短发组结构化规格（顶部形状/长度/两侧/刘海/
     发际线/卷直/渐变 + 正向词 + 负面词）；其他发型从描述关键词提取。
  ② qwen 文本解析：把发型名+描述解析为结构化 JSON，与词典比对，
     冲突时以词典为准并修正提示词（规格强制注入）。
  ③ qwen-vl 视觉核对：参考图生成后核对关键属性 JSON，不过则带修正
     提示词重生成（限 2 次，见 hairstyle_reference_cache），仍不过抛错
     上层不扣费、提示换描述/上传参考图。

降级：qwen 文本/VL 调用失败（未开通/超时/无 Key）不阻断全部生成：
日志 HAIR_REVIEW_V1 记录降级原因，词典规格提示词仍生效，
VL 不可用时放行但标记 unverified。

模型走环境变量（默认 qwen-plus / qwen3.8-flash，SCAN_MODEL_V1），Key 复用
DASHSCOPE_API_KEY（北京地域），requests 直调 DashScope 兼容模式。
紧急开关：HAIR_REVIEW_DISABLE=1 时跳过 ②③（词典规格仍注入）。
"""
import base64
import json
import os
import re

import requests

MARKER = "HAIR_REVIEW_V1"
REVIEW_VERSION = "v2"  # 缓存键版本，旧错图（v1 键）不再命中
CHAT_ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"

# 关键属性（会审比对字段）与 canonical 取值，词典/文本/VL 三方共用同一口径
KEY_ATTRS = ("top_shape", "length_band", "fringe", "texture", "fade")
ENUMS = {
    "top_shape": ("方形平顶", "水平平顶", "圆弧贴头", "自然圆润",
                  "栗子圆弧", "锅盖弧形", "蓬松", "自然"),
    "length_band": ("极短", "短", "中短", "中长", "长"),
    "fringe": ("无刘海", "极短碎发际", "短弧刘海", "齐刘海盖额",
               "斜刘海", "中分刘海", "碎盖刘海"),
    "texture": ("直发", "微卷", "卷发"),
    "fade": ("无渐变", "有渐变"),
}
# 文本/VL 返回的近义说法归一到 canonical
_SYNONYMS = {
    "方顶": "方形平顶", "平顶": "水平平顶", "圆顶": "圆弧贴头",
    "贴头圆弧": "圆弧贴头", "圆润": "自然圆润", "栗子形": "栗子圆弧",
    "锅盖形": "锅盖弧形", "碗盖": "锅盖弧形", "超短": "极短",
    "没有刘海": "无刘海", "无": "无刘海", "齐刘海": "齐刘海盖额",
    "盖额刘海": "齐刘海盖额", "碎刘海": "碎盖刘海", "空气刘海": "碎盖刘海",
    "自然直": "直发", "直": "直发", "卷": "卷发", "大卷": "卷发",
    "渐变": "有渐变", "两侧渐变": "有渐变", "不渐变": "无渐变",
}


def _spec(name, top_shape, length_band, length_mm, sides, fringe, hairline,
          texture, fade, positive, negative):
    return {
        "name": name,
        "attrs": {
            "top_shape": top_shape, "length_band": length_band,
            "length_mm": length_mm, "sides": sides, "fringe": fringe,
            "hairline": hairline, "texture": texture, "fade": fade,
        },
        "positive": positive,
        "negative": negative,
    }


# 易混短发组结构化词典（标准答案）。判别要点写死：顶部方/圆、长度档、
# 两侧、刘海/发际线、卷直、渐变，以及「不要什么」。
HAIRSTYLE_SPECS = {
    "板寸": _spec(
        "板寸", "方形平顶", "极短", "顶部约10-15毫米、两侧约3-6毫米",
        "两侧和后部明显短于顶部、轮廓方正硬朗", "无刘海",
        "前额发际线平直方正、露出整个额头", "直发", "无渐变",
        "板寸头：顶部剪成平整的方形平面、四个角方正分明，像一块平板扣在头顶；"
        "顶部约10-15毫米短而直立，两侧后部更短约3-6毫米，整体轮廓方正硬朗，"
        "前额发际线平直、完整露出额头，没有刘海",
        "不要圆弧形圆顶（那是圆寸），不要顶部圆润贴头，不要栗子头的圆润弧线和盖额短刘海，"
        "不要锅盖头的厚重盖额发盖和齐刘海，不要蓬松不要卷发，顶部不要留长、不要盖住额头"),
    "平头": _spec(
        "平头", "水平平顶", "短", "顶部约15-25毫米、两侧约3-8毫米",
        "两侧垂直剪短、与顶部形成直角转折", "无刘海",
        "前额发际线一条水平直线、露出整个额头", "直发", "无渐变",
        "平头：头顶是一个完全水平的平面，像桌面一样平，顶部约15-25毫米直立平整，"
        "两侧垂直剪短与顶部成直角，侧面轮廓方正；前额发际线水平笔直，露出额头，没有刘海",
        "不要锅盖头：不要厚重发盖盖住额头、不要齐刘海、不要圆弧形碗盖轮廓；"
        "不要圆寸的圆弧贴头顶，不要栗子头的圆润弧线，不要顶部隆起或圆润，不要蓬松卷发"),
    "圆寸": _spec(
        "圆寸", "圆弧贴头", "极短", "全头约6-10毫米均匀",
        "两侧与顶部长度接近、顺头型圆弧过渡", "无刘海",
        "发际线自然圆润、露出额头", "直发", "无渐变",
        "圆寸头：全头约6-10毫米均匀极短，顺着头骨长成圆弧形贴头轮廓，"
        "顶部两侧长度接近、过渡圆润，整体像一颗圆润的头型，没有刘海、露出额头",
        "不要板寸的方形平顶和方正棱角，不要平头的水平桌面顶，不要锅盖头盖额发盖，"
        "不要栗子头的前额弧线刘海，顶部不要留长、不要蓬松"),
    "寸头": _spec(
        "寸头", "圆弧贴头", "极短", "全头约3-6毫米均匀",
        "两侧与顶部一样极短贴头", "无刘海",
        "发际线自然、露出额头", "直发", "无渐变",
        "寸头：全头约3-6毫米极短均匀贴头，顺头骨自然圆弧，几乎看不出造型，"
        "没有刘海，完整露出额头和发际线",
        "不要留长，不要板寸的方形平顶，不要锅盖头或栗子头的盖额发盖和刘海，"
        "不要蓬松、不要卷发、不要渐变造型"),
    "毛寸": _spec(
        "毛寸", "自然圆润", "短", "顶部约10-15毫米、两侧约6-10毫米",
        "两侧短但不贴皮、自然过渡", "极短碎发际",
        "发际线自然、前额只有极短碎发不盖额", "直发", "无渐变",
        "毛寸头：顶部约10-15毫米短硬发茬、自然微微竖起带一点毛茸感，"
        "轮廓自然圆润不方正，两侧约6-10毫米，前额只有极短碎发际、不盖额头",
        "不要板寸的方形平整顶和方正棱角，不要圆寸那样全头均匀贴头，"
        "不要锅盖头/栗子头的盖额发盖，不要留长、不要卷发"),
    "栗子头": _spec(
        "栗子头", "栗子圆弧", "短", "顶部约20-35毫米、两侧约3-8毫米渐短",
        "两侧后部剪短收紧、与顶部圆弧形成对比", "短弧刘海",
        "前额一条圆润弧线、短刘海轻贴额头上部", "直发", "无渐变",
        "栗子头：顶部约20-35毫米、整体圆润饱满像一颗栗子，前额发际线是一条"
        "圆润弧线、短弧刘海轻贴额头上部，两侧后部剪短收紧，轮廓圆润无棱角",
        "不要板寸/平头的方形或水平平顶和方正棱角，不要锅盖头那样厚重发盖盖到眉毛、"
        "不要齐刘海，不要圆寸全头极短贴头，顶部不要剪平"),
    "锅盖头": _spec(
        "锅盖头", "锅盖弧形", "中短", "顶部发盖约40-70毫米、盖下两侧约3-8毫米",
        "发盖下方两侧剪短、发盖与两侧有清晰水平分界线", "齐刘海盖额",
        "齐刘海盖住额头到眉毛上方", "直发", "无渐变",
        "锅盖头（碗盖头）：顶部是一层厚重圆弧发盖约40-70毫米，像锅盖扣在头上，"
        "齐刘海平直盖住额头到眉毛上方，发盖边缘一圈水平分界线，"
        "分界线下方两侧后部剪短，整体圆弧碗形轮廓",
        "不要平头/板寸的极短平顶（锅盖头顶部是长而厚的发盖），不要露出额头，"
        "不要栗子头那样短而贴额的弧线刘海，不要圆寸极短贴头，不要蓬松卷发"),
    "渐变寸头": _spec(
        "渐变寸头", "自然圆润", "极短", "顶部约10-20毫米、两侧由贴皮渐变到顶部",
        "两侧后部皮肤渐变（fade）：下部近乎贴皮、向上逐渐变长", "无刘海",
        "发际线修整干净、露出额头", "直发", "有渐变",
        "渐变寸头：顶部约10-20毫米短发自然圆润，两侧后部做皮肤渐变，"
        "从下部近乎贴皮向上逐渐变长过渡到顶部，渐变层次清晰，没有刘海、露出额头",
        "不要两侧等长无渐变，不要锅盖头/栗子头的盖额发盖，不要顶部留长蓬松，"
        "不要板寸的方形平顶棱角"),
    "渐变板寸": _spec(
        "渐变板寸", "方形平顶", "极短", "顶部约10-15毫米、两侧渐变贴皮",
        "两侧后部皮肤渐变、顶部保持方形平面", "无刘海",
        "前额发际线平直方正、露出额头", "直发", "有渐变",
        "渐变板寸：顶部约10-15毫米剪成平整方形平面、棱角方正，"
        "两侧后部皮肤渐变从贴皮向上过渡，没有刘海、露出额头",
        "不要圆弧圆顶，不要锅盖头/栗子头盖额发盖，不要两侧等长无渐变，不要蓬松卷发"),
    "美式寸头": _spec(
        "美式寸头", "自然圆润", "极短", "顶部约8-15毫米、两侧渐变",
        "两侧后部渐变收紧", "无刘海",
        "发际线修整利落、露出额头", "直发", "有渐变",
        "美式寸头：顶部约8-15毫米极短自然，两侧后部渐变收紧，"
        "发际线修整利落，没有刘海、露出额头",
        "不要锅盖头/栗子头盖额发盖，不要顶部留长蓬松，不要两侧等长无渐变"),
}

# 别名 -> 标准名（精确命中用；子串扫描按长键优先，避免圆寸误命中寸头）
ALIASES = {
    "板寸头": "板寸", "平头寸": "平头", "圆寸头": "圆寸", "寸头发型": "寸头",
    "毛寸头": "毛寸", "栗子发型": "栗子头", "锅盖发型": "锅盖头",
    "碗盖头": "锅盖头", "渐变寸头发型": "渐变寸头",
}


def _norm(text):
    return "".join((text or "").split()).strip("，,。：:；;")


def lookup_spec(hairstyle_name="", description=""):
    """词典命中返回 spec，否则 None。
    发型名精确/别名优先；无名或名未命中时扫描描述（长键优先，
    且跳过「不要/不是X」这类否定提及）。"""
    name = _norm(hairstyle_name)
    if name in HAIRSTYLE_SPECS:
        return HAIRSTYLE_SPECS[name]
    if name in ALIASES:
        return HAIRSTYLE_SPECS[ALIASES[name]]
    text = description or ""
    keys = sorted(list(HAIRSTYLE_SPECS) + list(ALIASES), key=len, reverse=True)
    for key in keys:
        start = 0
        while True:
            idx = text.find(key, start)
            if idx < 0:
                break
            before = text[max(0, idx - 3):idx]
            if not any(neg in before for neg in ("不要", "不是", "别要", "非")):
                return HAIRSTYLE_SPECS[ALIASES.get(key, key)]
            start = idx + len(key)
    return None


def rule_parse(hairstyle_name="", description=""):
    """①词典规则解析：命中返回规格属性；未命中从描述关键词提取。"""
    spec = lookup_spec(hairstyle_name, description)
    if spec:
        return dict(spec["attrs"])
    text = f"{hairstyle_name or ''} {description or ''}"
    attrs = {}
    # 长度（长优先于短的复合词先判）
    if any(k in text for k in ("及腰", "长发", "披肩", "过肩", "大波浪", "黑长直", "长卷", "长直")):
        attrs["length_band"] = "长"
    elif any(k in text for k in ("锁骨发", "中长发", "及肩")):
        attrs["length_band"] = "中长"
    elif any(k in text for k in ("波波头", "bob", "Bob", "短发", "碎盖", "前刺", "背头", "侧分", "中分")):
        attrs["length_band"] = "短"
    elif any(k in text for k in ("寸头", "极短", "超短")):
        attrs["length_band"] = "极短"
    # 卷直
    if any(k in text for k in ("微卷", "自然卷")):
        attrs["texture"] = "微卷"
    elif any(k in text for k in ("羊毛卷", "大波浪", "波浪卷", "卷发", "法式卷", "慵懒卷", "纹理烫", "烫发", "卷")):
        attrs["texture"] = "卷发"
    elif any(k in text for k in ("直发", "黑长直", "长直", "顺直")):
        attrs["texture"] = "直发"
    # 刘海/分缝
    if any(k in text for k in ("齐刘海", "空气刘海")):
        attrs["fringe"] = "齐刘海盖额" if "齐刘海" in text else "碎盖刘海"
    elif "斜刘海" in text:
        attrs["fringe"] = "斜刘海"
    elif any(k in text for k in ("碎盖", "微分碎盖", "碎刘海")):
        attrs["fringe"] = "碎盖刘海"
    elif "中分" in text:
        attrs["fringe"] = "中分刘海"
    elif any(k in text for k in ("无刘海", "露额头", "露出额头", "大背头", "背头", "前刺")):
        attrs["fringe"] = "无刘海"
    # 渐变
    if "渐变" in text:
        attrs["fade"] = "有渐变"
    # 顶部形状（仅明确词）
    if any(k in text for k in ("蓬松", "高颅顶", "增高")):
        attrs["top_shape"] = "蓬松"
    # 颜色（非关键属性，仅记录）
    for color in ("黑色", "棕色", "栗色", "金色", "灰色", "红色", "蓝色", "粉色", "亚麻色", "奶奶灰"):
        if color in text:
            attrs["color"] = color
            break
    return attrs


def spec_prompt_text(spec):
    """词典规格 -> 提示词注入文本（正向判别 + 负面禁止）。"""
    a = spec["attrs"]
    return (
        f"【发型规格·必须严格遵守】{spec['positive']}。"
        f"顶部形状={a['top_shape']}，长度={a['length_mm']}，两侧={a['sides']}，"
        f"刘海={a['fringe']}，发际线={a['hairline']}，{a['texture']}，渐变={a['fade']}。"
        f"【禁止】{spec['negative']}。"
    )


def enrich_prompt(description, hairstyle_name=""):
    """生成提示词补判别正向+负面约束（词典命中时）。返回 (prompt, spec_name|None)。
    SCAN_KB_V1: 词典未命中时用 hairstyle_knowledge 194 条判别字段补充，
    知识库不可用/未命中则原样返回（降级，不破坏现有会审）。"""
    spec = lookup_spec(hairstyle_name, description)
    if spec:
        return f"{description}。{spec_prompt_text(spec)}", spec["name"]
    try:
        from hairstyle_knowledge import build_review_prompt
        kb_text = build_review_prompt(hairstyle_name, description)
        if kb_text:
            return f"{description}。{kb_text}", hairstyle_name or None
    except Exception as e:
        print(f"{MARKER} kb_degrade stage=enrich error={type(e).__name__}: {e}",
              flush=True)
    return description, None


def _canonical(key, value):
    v = _norm(str(value or ""))
    if not v or v in ("未知", "不确定", "null", "None"):
        return None
    if v in ENUMS.get(key, ()):
        return v
    return _SYNONYMS.get(v)


def normalize_attrs(raw):
    out = {}
    for key in KEY_ATTRS:
        v = _canonical(key, (raw or {}).get(key))
        if v:
            out[key] = v
    return out


def compare_attrs(expected, actual):
    """关键属性比对，返回不一致 {key: (期望, 实际)}；任一未知不判冲突。"""
    mismatches = {}
    for key in KEY_ATTRS:
        exp = _canonical(key, (expected or {}).get(key))
        act = _canonical(key, (actual or {}).get(key))
        if exp and act and exp != act:
            mismatches[key] = (exp, act)
    return mismatches


def correction_text(mismatches, spec=None):
    parts = [f"{k}应为「{exp}」不是「{act}」" for k, (exp, act) in mismatches.items()]
    text = "【修正·上一张参考图错误，必须改正】" + "；".join(parts) + "。"
    if spec:
        text += spec_prompt_text(spec)
    return text


# ---------------- qwen 文本 / VL 调用（降级不阻断） ----------------

def _review_disabled():
    return os.getenv("HAIR_REVIEW_DISABLE", "").strip() in ("1", "true", "True")


def _chat_payload(messages, model, json_mode):
    payload = {"model": model, "messages": messages, "temperature": 0}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _chat(messages, model, timeout, json_mode=False):
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError("DASHSCOPE_API_KEY 未配置")
    resp = requests.post(
        CHAT_ENDPOINT,
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json"},
        json=_chat_payload(messages, model, json_mode),
        timeout=timeout,
    )
    if resp.status_code != 200 and json_mode and resp.status_code == 400:
        # SCAN_MODEL_V1: 个别模型/地域不支持 response_format 时降级重试一次，
        # 仍靠提示词约束 JSON + _parse_json 校验，不静默吞错
        print(f"SCAN_MODEL_V1 json_mode_fallback model={model} "
              f"error=HTTP 400: {resp.text[:160]}", flush=True)
        resp = requests.post(
            CHAT_ENDPOINT,
            headers={"Authorization": f"Bearer {api_key}",
                     "Content-Type": "application/json"},
            json=_chat_payload(messages, model, False),
            timeout=timeout,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    content = resp.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):  # VL 兼容模式可能回分段
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content


def _parse_json(content):
    text = re.sub(r"```(?:json)?", "", content or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"无 JSON: {text[:120]}")
    return json.loads(m.group(0))


def _schema_hint():
    return "；".join(f"{k} 只能取 {'/'.join(v)}/未知" for k, v in ENUMS.items())


def text_parse(hairstyle_name="", description=""):
    """②qwen 文本解析描述为结构化 JSON。返回 (attrs|None, error|None)。"""
    if _review_disabled():
        return None, "disabled"
    model = os.getenv("HAIR_TEXT_MODEL", "qwen-plus")
    prompt = (
        "你是发型结构分析师。只输出一个 JSON 对象，不要解释。\n"
        f"发型名：{hairstyle_name or '（无）'}\n发型描述：{description}\n"
        f"按该发型本身的真实结构填写关键属性：{_schema_hint()}。\n"
        '格式：{"top_shape":"...","length_band":"...","fringe":"...",'
        '"texture":"...","fade":"..."}'
    )
    try:
        raw = _parse_json(_chat([{"role": "user", "content": prompt}], model, timeout=30, json_mode=True))
        return normalize_attrs(raw), None
    except Exception as e:  # 未开通/超时/解析失败 -> 降级
        print(f"{MARKER} degrade stage=text model={model} error={type(e).__name__}: {e}",
              flush=True)
        return None, f"{type(e).__name__}: {e}"


def vl_check(image_path, hairstyle_name="", description=""):
    """③qwen-vl 核对参考图关键属性。返回 (attrs|None, error|None)。"""
    if _review_disabled():
        return None, "disabled"
    model = os.getenv("HAIR_VL_MODEL", "qwen3.8-flash")  # SCAN_MODEL_V1 会审VL同步切换
    try:
        ext = os.path.splitext(image_path)[1].lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        with open(image_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        prompt = (
            "你是发型结构核查员。只看图中人物头发的实际样子，只输出一个 JSON 对象，不要解释。\n"
            f"目标发型：{hairstyle_name or description}\n"
            f"填写图中实际关键属性：{_schema_hint()}。\n"
            '格式：{"top_shape":"...","length_band":"...","fringe":"...",'
            '"texture":"...","fade":"..."}'
        )
        messages = [{"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": f"data:{mime};base64,{b64}"}},
            {"type": "text", "text": prompt},
        ]}]
        raw = _parse_json(_chat(messages, model, timeout=60, json_mode=True))
        return normalize_attrs(raw), None
    except Exception as e:  # 未开通/超时/解析失败 -> 降级放行 unverified
        print(f"{MARKER} degrade stage=vl model={model} error={type(e).__name__}: {e}",
              flush=True)
        return None, f"{type(e).__name__}: {e}"
