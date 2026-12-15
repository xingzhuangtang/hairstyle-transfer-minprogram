#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 一句话生成发型模块（RunningHub Stable-Hair 方案）
流程：
1. 上传客户照片和参考图到 RunningHub
2. 调用 klein-换发型V2 AI 应用
3. 下载结果
"""

import os
import time
import requests


class AIHairstyleGenerator:

    def __init__(self, api_key=None):
        # RunningHub 配置
        self.runninghub_api_key = api_key or os.getenv("RUNNINGHUB_API_KEY")
        
        if not self.runninghub_api_key:
            raise ValueError("未找到 RUNNINGHUB_API_KEY，请设置环境变量")

        print(f"✅ 初始化 AI 发型生成器（RunningHub 方案）")

    def generate(self, customer_image_url, description, local_customer_path=None,
                 reference_image_url=None, local_reference_path=None):
        """
        生成发型（RunningHub klein-换发型V2）
        
        Args:
            customer_image_url: 客户照片 URL
            description: 发型描述（用作补充提示词）
            local_customer_path: 客户照片本地路径
            reference_image_url: 参考发型图 URL
            local_reference_path: 参考发型图本地路径
        
        Returns:
            tuple: (result_url, info_dict)
        """
        print(f"\n✨ 开始 AI 发型生成（RunningHub）...")
        print(f"   客户照片：{customer_image_url[:80]}...")
        print(f"   描述：{description}")
        if reference_image_url:
            print(f"   参考图：{reference_image_url[:80]}...")

        start_time = time.time()

        try:
            from runninghub_client import RHClient
            rh_client = RHClient(api_key=self.runninghub_api_key)

            # Step 1: 准备图片（优先使用本地文件）
            customer_image_path = local_customer_path
            if not customer_image_path or not os.path.exists(customer_image_path):
                # 下载客户照片
                print(f"\n📥 下载客户照片...")
                resp = requests.get(customer_image_url, timeout=30)
                resp.raise_for_status()
                customer_image_path = f"static/uploads/customer_{int(time.time())}.jpg"
                os.makedirs("static/uploads", exist_ok=True)
                with open(customer_image_path, "wb") as f:
                    f.write(resp.content)
                print(f"   ✅ 已保存：{customer_image_path}")

            reference_image_path = local_reference_path
            if reference_image_url and (not reference_image_path or not os.path.exists(reference_image_path)):
                # 下载参考图
                print(f"\n📥 下载参考图...")
                resp = requests.get(reference_image_url, timeout=30)
                resp.raise_for_status()
                reference_image_path = f"static/uploads/reference_{int(time.time())}.jpg"
                os.makedirs("static/uploads", exist_ok=True)
                with open(reference_image_path, "wb") as f:
                    f.write(resp.content)
                print(f"   ✅ 已保存：{reference_image_path}")

            # Step 2: 上传图片到 RunningHub
            print(f"\n📤 上传图片到 RunningHub...")
            customer_rh_url = rh_client.upload_image(customer_image_path)
            
            reference_rh_url = None
            if reference_image_path:
                reference_rh_url = rh_client.upload_image(reference_image_path)
            else:
                # 如果没有参考图，使用默认发型图（可以用客户照片作为临时参考）
                reference_rh_url = customer_rh_url

            # Step 3: 提交任务
            task_id = rh_client.generate_hairstyle(
                portrait_url=customer_rh_url,
                hairstyle_url=reference_rh_url,
                long_hair=False,
                prompt=description
            )

            # Step 4: 等待任务完成
            result = rh_client.wait_for_task(task_id, max_wait_time=300)

            # Step 5: 获取结果 URL
            result_url = rh_client.get_result_url(result)
            if not result_url:
                raise Exception("任务完成但无结果图片")

            # Step 6: 下载结果
            result_filename = f"ai_hairstyle_{int(time.time())}.png"
            result_local_path = os.path.join("static/results", result_filename)
            rh_client.download_result(result_url, result_local_path)

            elapsed = time.time() - start_time
            print(f"\n✅ 发型生成成功! 耗时：{elapsed:.2f}秒")

            info = {
                "success": True,
                "elapsed_time": f"{elapsed:.2f}秒",
                "result_url": result_url,
                "task_id": task_id,
                "description": description,
            }

            return result_url, info

        except Exception as e:
            error_msg = f"AI 发型生成异常：{str(e)}"
            print(f"   ❌ {error_msg}")
            return None, {"success": False, "error": error_msg}
