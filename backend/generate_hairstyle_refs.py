#!/usr/bin/env python3
"""生成热门发型参考图（真实人像）"""

import os
import httpx
import certifi
import time
import requests

API_KEY = os.getenv("DASHSCOPE_API_KEY")
ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"

HAIRSTYLES = [
    ("qianci.png", "A young Chinese man with short forward-spiky hairstyle, hair standing up and forward, clean-shaven sides, professional studio portrait, neutral expression, plain white background, photorealistic, high quality"),
    ("yangmaojuan.png", "A young Chinese woman with tight woolly curly hair, small tight curls all over head, voluminous curly hairstyle, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("wenlitang.png", "A young Korean man with textured perm hairstyle, soft wavy texture, medium length hair with natural waves, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("beitou.png", "A young Chinese man with slicked back hairstyle, hair combed back neatly, professional business look, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("zhongfen.png", "A young Chinese woman with long middle-parted hair, hair flowing down naturally, center part, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("cuntou.png", "A young Chinese man with buzz cut hairstyle, very short hair all over, clean and neat, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("fashijuan.png", "A young French woman with loose romantic curls, voluminous wavy hair, elegant french style, professional studio portrait, neutral expression, plain white background, photorealistic"),
    ("cefenduanfa.png", "A young Chinese man with side-parted short hair, clean side part, professional and neat, professional studio portrait, neutral expression, plain white background, photorealistic"),
]

def generate_image(prompt, output_path):
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "X-DashScope-Async": "enable",
    }

    request_data = {
        "model": "wan2.5-t2i-preview",
        "input": {"prompt": prompt},
        "parameters": {"n": 1, "size": "1024*1024"},
    }

    with httpx.Client(verify=certifi.where(), timeout=120) as client:
        response = client.post(ENDPOINT, headers=headers, json=request_data)

    if response.status_code != 200:
        print(f"❌ {output_path} API调用失败: {response.status_code}")
        return False

    result = response.json()
    task_id = result.get("output", {}).get("task_id")
    if not task_id:
        print(f"❌ {output_path} 无task_id")
        return False

    query_url = f"https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"
    auth_header = {"Authorization": f"Bearer {API_KEY}"}

    for i in range(60):
        time.sleep(10)
        with httpx.Client(verify=certifi.where(), timeout=30) as client:
            resp = client.get(query_url, headers=auth_header)

        if resp.status_code != 200:
            continue

        status = resp.json().get("output", {}).get("task_status")
        if status == "SUCCEEDED":
            img_url = resp.json()["output"]["results"][0]["url"]
            print(f"   📥 下载图片...")
            # 用 requests 下载，避免 httpx SSL 问题
            for retry in range(3):
                try:
                    img_resp = requests.get(img_url, timeout=60)
                    if img_resp.status_code == 200:
                        with open(output_path, "wb") as f:
                            f.write(img_resp.content)
                        size_kb = len(img_resp.content) / 1024
                        print(f"✅ {output_path} ({size_kb:.0f}KB)")
                        return True
                except Exception as e:
                    print(f"   ⚠️ 下载重试 {retry+1}: {e}")
                    time.sleep(5)
            print(f"❌ {output_path} 下载失败")
            return False
        elif status == "FAILED":
            msg = resp.json().get("output", {}).get("message", "未知错误")
            print(f"❌ {output_path} 生成失败: {msg}")
            return False
        else:
            print(f"   ⏳ 等待中... ({i+1})")

    print(f"❌ {output_path} 超时")
    return False

if __name__ == "__main__":
    output_dir = "/Users/tangxingzhuang/5.3_server/backend/static/hairstyle_refs"
    os.makedirs(output_dir, exist_ok=True)

    for filename, prompt in HAIRSTYLES:
        output_path = os.path.join(output_dir, filename)
        print(f"\n🎨 生成 {filename}...")
        generate_image(prompt, output_path)

    print("\n✅ 所有参考图生成完成")
