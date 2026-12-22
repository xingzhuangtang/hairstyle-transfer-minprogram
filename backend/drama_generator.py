#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
短剧主角生成器（RunningHub MiniMax H3 图生视频）

应用：(10Eros-Max V3) Minimax图生视频BF16高质量加速版V3
应用 ID：2099076621587279873
节点映射（2026-12-17 tang 提供 API 示例确认）：
    图片槽位 x9：47,112,113,114,115,131,133,383,384（fieldName=image）
    时长：20（fieldName=value，默认 6 秒）
    提示词：43（fieldName=value）
    画幅：123（megapixels / aspect_ratio）
    参考图尺寸：136（ref_image_size=match）
其余节点（vae/unet/clip/steps/seed 等）不传，使用应用默认值。

注意：该应用是多图参考型，默认提示词引用图1-图9 预置人物/场景。
为避免预置人物串入，9 个图片槽位全部填客户的新发型结果图，
提示词明确以图1人物为主角。
"""

import logging
logger = logging.getLogger(__name__)

import os
import random
import json
import time
import requests

WEBAPP_ID = os.getenv("RUNNINGHUB_DRAMA_WEBAPP_ID", "2099076621587279873")

NODE_IMAGE_SLOTS = ["47", "112", "113", "114", "115", "131", "133", "383", "384"]
NODE_DURATION = "20"
NODE_PROMPT = "43"
NODE_ASPECT_RATIO = "123"

DRAMA_DURATION = 6  # 作者推荐 6 秒起步
DRAMA_MEGAPIXELS = "0.7"  # 标准档（0.4 试片 / 0.7 标准 / 0.98 高清）
DRAMA_ASPECT = "9:16"
DRAMA_MAX_RETRIES = 3  # 最大重试次数
DRAMA_RETRY_DELAY = 30  # 重试间隔（秒）

# 可重试的错误关键词
RETRYABLE_ERRORS = [
    "OutOfMemoryError",
    "显存不足",
    "VRAM",
    "服务繁忙",
    "超时",
    "timeout",
    "资源不足",
    "队列已满",
]

# 短剧场景模板：key -> {name 展示名, prompt 中文提示词（H3 支持中文）}
DRAMA_TEMPLATES = {
    "ceo": {
        "name": "霸总办公室",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。请根据主角的形象和气质，自动为他/她创作一段6秒霸总短剧剧情：豪华总裁办公室场景，自行设计最适合主角的出场方式、动作、镜头运动和一句有记忆点的中文台词，带环境音效和背景音乐，电影感光影，竖屏。剧情要完整、有反转感或爽感，不要出现其他主要人物。",
    },
    "ancient": {
        "name": "古装江湖",
        "prompt": "图1人物是唯一主角，保持图1人物的脸和发型完全一致，换上最适合主角气质的古装。请根据主角的形象，自动创作一段6秒古装江湖短剧剧情：自行设计场景、动作、镜头运动和一句有记忆点的中文台词，带风声等环境音效和背景音乐，电影感光影，竖屏。剧情要完整、有侠气，不要出现其他主要人物。",
    },
    "workplace": {
        "name": "职场逆袭",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。请根据主角的形象和气质，自动为他/她创作一段6秒职场逆袭短剧剧情：现代办公室场景，自行设计最适合主角的高光出场、动作、镜头运动和一句有记忆点的中文台词，带环境音效和背景音乐，电影感光影，竖屏。剧情要有爽感，不要出现其他主要人物。",
    },
    "city_night": {
        "name": "都市夜景",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。请根据主角的形象和气质，自动为他/她创作一段6秒都市夜景短剧剧情：霓虹夜街场景，自行设计最适合主角的氛围、动作、镜头运动和一句有记忆点的中文台词，带环境音效和背景音乐，电影感光影，竖屏。剧情要有故事感，不要出现其他主要人物。",
    },
}


# 素描风格短剧模板：style -> {name, prompt}。整个世界保持该画风，人物才合理。
# style 取值与素描优化 sketch_style 一致：pencil/ink/anime/vivid（vivid=淡彩）
SKETCH_DRAMA_TEMPLATES = {
    "pencil": {
        "name": "铅笔素描短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是黑白铅笔素描世界：一本速写本活了过来，人物从纸面上走出，背景的街道/房间由铅笔线条和排线阴影实时生长勾勒，带纸纹质感。请根据主角形象自动创作一段6秒铅笔素描动画剧情：自行设计出场、动作、镜头运动和一句有记忆点的中文台词，带铅笔沙沙声等环境音和背景音乐，竖屏。全程保持黑白素描画风，不要变成真人或彩色，不要出现其他主要人物。",
    },
    "ink": {
        "name": "水墨短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸和发型完全一致。整个画面是中国水墨画世界：人物是水墨画中人，衣袂化成墨迹，背景是留白的山水、云雾和远山，雨落成墨点，墨色浓淡晕染。请根据主角形象自动创作一段6秒水墨江湖短剧剧情：自行设计场景、动作、镜头运动和一句有记忆点的中文台词，带风声雨声等环境音和古琴背景音乐，竖屏。全程保持水墨画风，不要变成真人实拍，不要出现其他主要人物。",
    },
    "anime": {
        "name": "动漫短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是日式动漫番剧世界：人物是番剧主角，背景是动漫风格的校园/都市/街道，有速度线、樱花或光影特写。请根据主角形象自动创作一段6秒动漫番剧开场剧情：自行设计出场、动作、镜头运动和一句有记忆点的中文台词，带环境音和热血背景音乐，竖屏。全程保持日式动漫画风，不要变成真人实拍，不要出现其他主要人物。",
    },
    "vivid": {
        "name": "淡彩短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是淡彩水彩绘本世界：柔和的水彩色彩、铅笔底稿线条、绘本翻页感，背景是午后街道或咖啡馆等治愈日常场景。请根据主角形象自动创作一段6秒淡彩绘本短剧剧情：自行设计出场、动作、镜头运动和一句温暖有记忆点的中文台词，带环境音和轻柔背景音乐，竖屏。全程保持淡彩水彩画风，不要变成真人实拍，不要出现其他主要人物。",
    },
}
# 兼容别名
SKETCH_DRAMA_TEMPLATES["watercolor"] = SKETCH_DRAMA_TEMPLATES["vivid"]

# 发型立体展示 HAIR_SHOWCASE_V1：提取发型（无面容）给发型师研究，style='hair_showcase'
SKETCH_DRAMA_TEMPLATES["hair_showcase"] = {
    "name": "发型立体展示",
    "prompt": "图1是提取出的发型（只有发型、没有面容）。请把图1发型完整呈现在一个无面容的专业发型展示模特头/假发支架上，严格锁定发型的形状、长度、颜色、层次、卷度和发尾走向完全不变，不变形、不增减发量。纯色影棚背景，均匀柔和的专业布光。镜头围绕发型做360度缓慢水平旋转展示，同时轻微上下俯仰，从正面、侧面、背面、顶部多角度清晰展示发型轮廓、层次结构和发尾细节，方便发型师研究。6秒竖屏，画面稳定流畅。不要出现真人面孔、不要人物、不要台词、不要文字水印，可带轻柔背景音乐。",
}


class DramaNotConfigured(Exception):
    """保留兼容：节点已写死，正常不会触发"""


def is_configured():
    return True


def _fetch_node_info_list(api_key):
    """自动拉取应用当前 nodeInfoList（作者改节点后自适应）。失败返回 None。"""
    import requests
    try:
        resp = requests.get(
            "https://www.runninghub.cn/api/webapp/apiCallDemo",
            params={"webappId": WEBAPP_ID, "apiKey": api_key},
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
        )
        data = resp.json()
        nodes = (data.get("data") or {}).get("nodeInfoList") or data.get("nodeInfoList")
        if nodes:
            print(f"🎬 自动取节点成功: {[(n.get('nodeId'), n.get('fieldName')) for n in nodes]}")
            return nodes
        print(f"⚠️ 自动取节点无数据: {str(data)[:300]}")
    except Exception as e:
        print(f"⚠️ 自动取节点失败: {e}")
    return None


def _is_retryable_error(error_msg):
    """检查错误是否可重试"""
    error_str = str(error_msg).lower()
    for keyword in RETRYABLE_ERRORS:
        if keyword.lower() in error_str:
            return True
    return False


def generate_drama(image_path, template_key, style=None):
    # style 合法时用素描风格模板覆盖场景模板
    if style and style in SKETCH_DRAMA_TEMPLATES:
        prompt_text = SKETCH_DRAMA_TEMPLATES[style]["prompt"]
    elif template_key in DRAMA_TEMPLATES:
        prompt_text = DRAMA_TEMPLATES[template_key]["prompt"]
    else:
        raise ValueError(f"未知短剧模板: {template_key}") 

    # 直接使用 requests，不依赖 runninghub_sdk
    import requests
    api_key = os.getenv("RUNNINGHUB_API_KEY")
    if not api_key:
        raise ValueError("未找到 RUNNINGHUB_API_KEY")

    last_error = None
    for attempt in range(DRAMA_MAX_RETRIES):
        if attempt > 0:
            print(f"🔄 第 {attempt + 1} 次重试（共 {DRAMA_MAX_RETRIES} 次）...")
            logger.info(f"🎬 DRAMA 重试 {attempt + 1}/{DRAMA_MAX_RETRIES}")
            time.sleep(DRAMA_RETRY_DELAY)

        try:
            # 上传图片
            print(f"📤 上传图片到 RunningHub: {image_path}")
            with open(image_path, "rb") as f:
                resp = requests.post(
                    "https://www.runninghub.cn/openapi/v2/media/upload/binary",
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": f},
                    timeout=60,
                )
            data = resp.json()
            if data.get("code") != 0:
                raise Exception(f"图片上传失败: {data}")
            image_url = data.get("data", {}).get("download_url")
            print(f"   ✅ 图片已上传: {image_url[:60]}...")

            prompt = prompt_text

            fetched = None
            for _ in range(3):
                fetched = _fetch_node_info_list(api_key)
                if fetched:
                    break
            if not fetched:
                print("🎬 DRAMA_V2 自动取节点3次失败，用写死节点继续")
            node_info_list = []
            if fetched:
                print(f"✅ 自动获取到 {len(fetched)} 个节点，使用动态节点")
                # 以应用当前节点为准：默认值原样回传，只覆盖图片/提示词/时长/画幅/种子
                # 必须传递所有节点，包括音频节点（即使值为"None"）
                for n in fetched:
                    node_id = str(n.get("nodeId"))
                    field = n.get("fieldName")
                    original_value = n.get("fieldValue")
                    value = original_value
                    # 覆盖需要修改的字段
                    if field == "image":
                        value = image_url
                        print(f"  替换图片节点: {node_id}")
                    elif field == "text" and isinstance(value, str) and len(value) > 50:
                        value = prompt
                        print(f"  替换提示词节点: {node_id}")
                    elif field == "value" and node_id == NODE_DURATION:
                        value = str(DRAMA_DURATION)
                        print(f"  替换时长节点: {node_id}")
                    elif field == "aspect_ratio":
                        value = DRAMA_ASPECT
                        print(f"  替换画幅节点: {node_id}")
                    elif field == "seed":
                        value = str(random.randint(0, 2**31 - 1))
                        print(f"  替换种子节点: {node_id}")
                    # 音频节点直接传递，不跳过（API要求所有节点都必须存在）
                    node_info_list.append({"node_id": node_id, "field_name": field, "field_value": value})
            else:
                # 备用：完整节点列表（包含音频节点）
                node_info_list = [
                    # 9个图片槽位
                    {"node_id": node_id, "field_name": "image", "field_value": image_url}
                    for node_id in NODE_IMAGE_SLOTS
                ]
                node_info_list += [
                    # 索引节点
                    {"node_id": "155", "field_name": "index", "field_value": "1"},
                    {"node_id": "324", "field_name": "index", "field_value": "1"},
                    {"node_id": "277", "field_name": "index", "field_value": "0"},
                    {"node_id": "117", "field_name": "index", "field_value": "1"},
                    {"node_id": "159", "field_name": "index", "field_value": "0"},
                    {"node_id": "244", "field_name": "index", "field_value": "0"},
                    {"node_id": "415", "field_name": "index", "field_value": "0"},
                    # 值节点
                    {"node_id": NODE_DURATION, "field_name": "value", "field_value": str(DRAMA_DURATION)},
                    {"node_id": "172", "field_name": "value", "field_value": "根据图像识别适合他的酷炫感和节奏感。"},
                    # 提示词
                    {"node_id": NODE_PROMPT, "field_name": "text", "field_value": prompt},
                    # LoRA
                    {"node_id": "442", "field_name": "lora_name", "field_value": "H3电影感V2.0.safetensors"},
                    {"node_id": "442", "field_name": "strength_model", "field_value": "0.6"},
                    # 画幅和种子
                    {"node_id": NODE_ASPECT_RATIO, "field_name": "aspect_ratio", "field_value": DRAMA_ASPECT},
                    {"node_id": "393", "field_name": "seed", "field_value": str(random.randint(0, 2**31 - 1))},
                    # 音频节点（必须包含，即使值为"None"）
                    {"node_id": "116", "field_name": "audio", "field_value": "None"},
                    {"node_id": "135", "field_name": "audio", "field_value": "None"},
                    {"node_id": "136", "field_name": "audio", "field_value": "None"},
                ]

            # 发送全部节点，只覆盖需要修改的字段（图片/提示词/时长/画幅/种子）
            # 不剔除任何节点，避免工作流缺少必要组件（VAE、采样器等）
            payload_nodes = [
                {"nodeId": n["node_id"], "fieldName": n["field_name"], "fieldValue": n["field_value"]}
                for n in node_info_list
            ]
            print(f"🎬 DRAMA_V2 直连提交 app={WEBAPP_ID} nodes={len(payload_nodes)}个")
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
            
            # 提交任务（最多重试3次节点不匹配问题）
            data = {}
            for submit_attempt in range(3):
                body = {"nodeInfoList": payload_nodes, "instanceType": "plus", "usePersonalQueue": "false"}
                resp = requests.post(
                    f"https://www.runninghub.cn/openapi/v2/run/ai-app/{WEBAPP_ID}",
                    json=body, headers=headers, timeout=60,
                )
                data = resp.json()
                print(f"🎬 提交尝试 {submit_attempt+1}: {data}")
                
                error_code = str(data.get("errorCode", ""))
                if error_code == "803":
                    print(f"   节点不匹配，移除有问题的节点重试...")
                    # 移除不存在的节点后重试
                    error_msg = data.get("errorMessage", "")
                    import re
                    match = re.search(r"nodeId=(\d+)", error_msg)
                    if match:
                        bad_node = match.group(1)
                        payload_nodes = [n for n in payload_nodes if n["nodeId"] != bad_node]
                        print(f"   移除节点 {bad_node}，剩余 {len(payload_nodes)} 个")
                        continue
                if not error_code or error_code == "0":
                    break
                break
            
            print(f"🎬 DRAMA_V2 最终响应: {str(data)[:500]}")
            logger.info(f"🎬 DRAMA_V2 最终响应：{str(data)[:500]}")
            task_id = data.get("taskId") or (data.get("data") or {}).get("taskId")
            if not task_id:
                raise Exception(f"短剧任务提交失败: {str(data)[:300]}")

            start = time.time()
            while time.time() - start < 1200:  # 20 分钟超时
                q = requests.post(
                    "https://www.runninghub.cn/openapi/v2/query",
                    json={"taskId": task_id}, headers=headers, timeout=60,
                ).json()
                status = q.get("status") or (q.get("data") or {}).get("status")
                elapsed = int(time.time() - start)
                print(f"🎬 DRAMA_V2 状态: {status} (已等待 {elapsed}秒)")
                if status == "SUCCESS":
                    results = q.get("results") or (q.get("data") or {}).get("results") or []
                    for r in results:
                        if r.get("url"):
                            print(f"🎬 DRAMA_V2 用量: {q.get('usage')}")
                            return r["url"]
                    raise Exception("短剧生成完成但未返回视频地址")
                if status in ("FAILED", "FAIL", "ERROR"):
                    # 记录完整响应以便调试
                    logger.info(f"🎬 DRAMA_V2 失败完整响应：{str(q)}")
                    print(f"🎬 DRAMA_V2 失败完整响应：{str(q)}")
                    failed_reason = q.get('failedReason') or {}
                    error_msg = failed_reason.get('exception_message') or q.get('errorMessage') or str(q)[:300]
                    
                    # 检查是否可重试
                    if _is_retryable_error(error_msg) and attempt < DRAMA_MAX_RETRIES - 1:
                        print(f"⚠️ 检测到可重试错误: {error_msg[:100]}")
                        last_error = error_msg
                        break  # 跳出 while 循环，进入下一次 for 重试
                    else:
                        raise Exception(f"短剧任务失败：{error_msg}")
                time.sleep(30)  # 30秒轮询一次，适合长时间任务
            else:
                # while 循环正常结束（超时）
                timeout_msg = "短剧生成超时（1200秒）"
                if attempt < DRAMA_MAX_RETRIES - 1:
                    print(f"⚠️ {timeout_msg}，准备重试...")
                    last_error = timeout_msg
                    continue
                raise Exception(timeout_msg)
                
        except Exception as e:
            error_msg = str(e)
            logger.error(f"❌ 短剧生成异常: {error_msg}")
            
            # 检查是否可重试的错误
            if _is_retryable_error(error_msg) and attempt < DRAMA_MAX_RETRIES - 1:
                print(f"⚠️ 检测到可重试错误: {error_msg[:100]}")
                last_error = error_msg
                continue
            else:
                raise
    
    # 所有重试都失败
    raise Exception(f"短剧生成失败（已重试 {DRAMA_MAX_RETRIES} 次）: {last_error}")
