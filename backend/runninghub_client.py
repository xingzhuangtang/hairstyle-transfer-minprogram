#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RunningHub API 客户端（直接使用 requests，不依赖 SDK）
"""

import os
import time
import requests

from secure_download import IMAGE_MAX_BYTES, safe_download_to_file  # SEC_FILE_V1


class RHClient:
    """RunningHub API 客户端封装"""

    # AI 应用 ID: klein-换发型 V2
    WEBAPP_ID = "2074434161011683330"
    
    # 节点 ID 映射
    NODE_PORTRAIT = "315"      # 人像图
    NODE_HAIRSTYLE = "270"     # 发型图
    NODE_LONG_HAIR = "422"     # 长发及腰 (BOOLEAN)
    NODE_PROMPT = "411"        # 补充提示词 (STRING)

    def __init__(self, api_key=None):
        self.api_key = (api_key or os.getenv("RUNNINGHUB_API_KEY") or "").strip().strip(chr(34)).strip(chr(39)).strip()  # GEN_FIX_V1 清洗引号空格
        if not self.api_key:
            raise ValueError("未找到 RUNNINGHUB_API_KEY")

        print(f"✅ 初始化 RunningHub 客户端")
        print("GEN_FIX_V1 runninghub key loaded len=%d" % len(self.api_key))

    def upload_image(self, image_path):
        """上传图片到 RunningHub。GEN_FIX_V1: 超时/5xx重试3次，Key无效明确报错。"""
        print(f"\n📤 上传图片：{image_path}")
        last=None
        for attempt in range(1,4):
            try:
                with open(image_path, "rb") as f:
                    resp = requests.post(
                        "https://www.runninghub.cn/openapi/v2/media/upload/binary",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        files={"file": f},
                        timeout=(10,60),
                    )
                data = resp.json()
                if data.get("code") != 0:
                    msg=str(data.get("msg") or data)
                    if "API Key" in msg or "api key" in msg.lower():
                        raise Exception("RUNNINGHUB_KEY_INVALID: RunningHub API Key不存在或已失效，请检查 backend/.env 的 RUNNINGHUB_API_KEY 是否为最新Key（不要带引号），本次未扣费")
                    raise Exception(f"图片上传失败：{data}")
                url = data.get("data", {}).get("download_url")
                print(f"   ✅ 上传成功 attempt={attempt}")
                return url
            except Exception as e:
                last=e
                if "RUNNINGHUB_KEY_INVALID" in str(e): raise
                print(f"GEN_FIX_V1 upload retry attempt={attempt} error={type(e).__name__}")
                if attempt<3: time.sleep(2*attempt)
        raise Exception(f"图片上传失败（重试3次）：{last}")

    def generate_hairstyle(self, portrait_url, hairstyle_url, long_hair=False, prompt=""):
        """
        生成发型
        
        Args:
            portrait_url: 人像图 URL
            hairstyle_url: 发型图 URL
            long_hair: 是否长发及腰
            prompt: 补充提示词
        
        Returns:
            str: 任务 ID
        """
        print(f"\n🚀 提交发型生成任务...")
        print(f"   人像图：{portrait_url[:80]}...")
        print(f"   发型图：{hairstyle_url[:80]}...")
        
        node_info_list = [
            {"nodeId": self.NODE_PORTRAIT, "fieldName": "image", "fieldValue": portrait_url},
            {"nodeId": self.NODE_HAIRSTYLE, "fieldName": "image", "fieldValue": hairstyle_url},
            {"nodeId": self.NODE_LONG_HAIR, "fieldName": "value", "fieldValue": str(long_hair).lower()},
            {"nodeId": self.NODE_PROMPT, "fieldName": "Text", "fieldValue": prompt},
        ]
        
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        body = {"nodeInfoList": node_info_list, "instanceType": "default", "usePersonalQueue": "false"}
        
        resp = requests.post(
            f"https://www.runninghub.cn/openapi/v2/run/ai-app/{self.WEBAPP_ID}",
            json=body, headers=headers, timeout=60,
        )
        data = resp.json()
        task_id = data.get("taskId")
        if not task_id:
            raise Exception(f"任务提交失败：{data}")
        print(f"   ✅ 任务已提交：{task_id}")
        return task_id

    def wait_for_task(self, task_id, max_wait_time=300):
        """等待任务完成"""
        print(f"\n⏳ 等待任务完成：{task_id}")
        
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        start_time = time.time()
        
        while time.time() - start_time < max_wait_time:
            resp = requests.post(
                "https://www.runninghub.cn/openapi/v2/query",
                json={"taskId": task_id}, headers=headers, timeout=60,
            )
            data = resp.json()
            status = data.get("status")
            
            print(f"   状态：{status}")
            
            if status == "SUCCESS":
                print(f"   ✅ 任务完成")
                return data
            elif status in ["FAIL", "FAILED", "ERROR"]:
                raise Exception(f"任务失败：{data.get('errorMessage', '未知错误')}")
            
            time.sleep(5)
        
        raise Exception(f"任务超时（{max_wait_time}秒）")

    def get_result_url(self, query_result):
        """获取结果图片 URL"""
        results = query_result.get("results", [])
        if results:
            result = results[0]
            if isinstance(result, dict):
                return result.get("url")
        return None

    def download_result(self, image_url, save_path):
        """下载结果图片"""
        print(f"\n📥 下载结果：{image_url[:80]}...")
        # SEC_FILE_V1 RunningHub 结果图白名单安全下载落盘
        safe_download_to_file(image_url, save_path,
                              max_bytes=IMAGE_MAX_BYTES,
                              timeout=(10, 60), kind="image")
        
        print(f"   ✅ 下载成功：{save_path}")
        return save_path
