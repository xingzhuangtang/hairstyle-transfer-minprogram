#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RunningHub API 客户端（使用官方 SDK）
"""

import os
import time
import requests
from runninghub_sdk import RunningHubClient, NodeInput


class RHClient:
    """RunningHub API 客户端封装"""

    # AI 应用 ID: klein-换发型V2
    WEBAPP_ID = "2074434161011683330"
    
    # 节点 ID 映射
    NODE_PORTRAIT = "315"      # 人像图
    NODE_HAIRSTYLE = "270"     # 发型图
    NODE_LONG_HAIR = "422"     # 长发及腰 (BOOLEAN)
    NODE_PROMPT = "411"        # 补充提示词 (STRING)

    def __init__(self, api_key=None):
        self.api_key = api_key or os.getenv("RUNNINGHUB_API_KEY")
        if not self.api_key:
            raise ValueError("未找到 RUNNINGHUB_API_KEY")

        self.client = RunningHubClient(api_key=self.api_key)
        print(f"✅ 初始化 RunningHub 客户端")
        print(f"   API Key: {self.api_key[:10]}...")

    def upload_image(self, image_path):
        """上传图片到 RunningHub"""
        print(f"\n📤 上传图片：{image_path}")
        result = self.client.upload_image(image_path)
        url = result.get("downloadUrl")
        print(f"   ✅ 上传成功：{url[:80]}...")
        return url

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
            NodeInput(node_id=self.NODE_PORTRAIT, field_name="image", field_value=portrait_url),
            NodeInput(node_id=self.NODE_HAIRSTYLE, field_name="image", field_value=hairstyle_url),
            NodeInput(node_id=self.NODE_LONG_HAIR, field_name="value", field_value=long_hair),
            NodeInput(node_id=self.NODE_PROMPT, field_name="Text", field_value=prompt),
        ]
        
        result = self.client.run_ai_app(self.WEBAPP_ID, node_info_list=node_info_list)
        task_id = result.task_id
        print(f"   ✅ 任务已提交：{task_id}")
        return task_id

    def wait_for_task(self, task_id, max_wait_time=300):
        """等待任务完成"""
        print(f"\n⏳ 等待任务完成：{task_id}")
        
        start_time = time.time()
        
        while time.time() - start_time < max_wait_time:
            result = self.client.query_v2(task_id)
            status = result.status
            
            print(f"   状态：{status}")
            
            if status.value == "SUCCESS":
                print(f"   ✅ 任务完成")
                return result
            elif status.value in ["FAIL", "ERROR"]:
                raise Exception(f"任务失败")
            
            time.sleep(5)
        
        raise Exception(f"任务超时（{max_wait_time}秒）")

    def get_result_url(self, query_result):
        """获取结果图片 URL"""
        if query_result.results:
            result = query_result.results[0]
            if isinstance(result, dict):
                return result.get("url")
            else:
                return result.url
        return None

    def download_result(self, image_url, save_path):
        """下载结果图片"""
        print(f"\n📥 下载结果：{image_url[:80]}...")
        response = requests.get(image_url, timeout=60)
        response.raise_for_status()
        
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        with open(save_path, "wb") as f:
            f.write(response.content)
        
        print(f"   ✅ 下载成功：{save_path}")
        return save_path
