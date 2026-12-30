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

from secure_download import (  # SEC_FILE_V1
    IMAGE_MAX_BYTES, SafeDownloadError, safe_download)


def _derive_long_hair(description):
    """RESULT_GUARD_V1: long_hair 按描述简单推导（原硬编码 False）。
    短发关键词优先，避免「长发改短发」类描述误判；无命中默认 False。"""
    text = description or ""
    short_keys = ("短发", "寸头", "平头", "板寸", "短卷", "超短", "精灵头", "挂耳短")
    long_keys = ("长发", "长卷", "大波浪", "披肩", "过肩", "及腰", "锁骨发",
                 "长直", "黑长直", "波浪卷", "羊毛卷", "法式卷", "慵懒卷")
    if any(k in text for k in short_keys):
        return False
    return any(k in text for k in long_keys)



def _download_with_retry(url, attempts=3):
    """GEN_FIX_V1 OSS下载超时重试，避免connect timeout直接500。"""
    last=None
    for i in range(1, attempts+1):
        try:
            # SEC_FILE_V1 客户图/参考图 URL 白名单安全下载（防 SSRF）
            resp=safe_download(url, max_bytes=IMAGE_MAX_BYTES,
                               timeout=(10,30), kind="image")
            resp.raise_for_status()
            return resp
        except SafeDownloadError:
            raise  # SEC_FILE_V1 白名单/内网拦截不重试
        except Exception as e:
            last=e
            print(f"GEN_FIX_V1 download retry attempt={i} error={type(e).__name__}")
            if i<attempts: time.sleep(2*i)
    raise Exception(f"图片下载失败（重试{attempts}次），请检查网络后重试，本次未扣费：{last}")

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
        # RESULT_GUARD_V1 堵源头：无参考图时禁止把客户原图同时当人像图和
        # 发型参考图喂 RunningHub（节点315/270 同图必然弱变化/无变化）。
        # 当前通道无纯文本生成、发型库款式也无可用参考图字段，故明确拦截，
        # 由调用方提示客户上传参考图；此处不生成、不扣费。
        if not reference_image_url and not local_reference_path:
            print("RESULT_GUARD_V1 service_type=ai_hairstyle ok=False reason=reference_image_required")
            return None, {"success": False, "code": "REFERENCE_IMAGE_REQUIRED",
                          "error": "一句话生成需要一张发型参考图才能换出新发型，本次未扣费。请上传一张想要的发型参考图后再生成。"}
        if reference_image_url and customer_image_url and reference_image_url.strip() == customer_image_url.strip():
            print("RESULT_GUARD_V1 service_type=ai_hairstyle ok=False reason=reference_same_as_customer")
            return None, {"success": False, "code": "REFERENCE_IMAGE_REQUIRED",
                          "error": "参考图不能和你的照片是同一张，本次未扣费。请上传一张想要的发型参考图后再生成。"}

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
                resp = _download_with_retry(customer_image_url)  # GEN_FIX_V1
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
                resp = _download_with_retry(reference_image_url)  # GEN_FIX_V1
                resp.raise_for_status()
                reference_image_path = f"static/uploads/reference_{int(time.time())}.jpg"
                os.makedirs("static/uploads", exist_ok=True)
                with open(reference_image_path, "wb") as f:
                    f.write(resp.content)
                print(f"   ✅ 已保存：{reference_image_path}")

            # Step 2: 上传图片到 RunningHub
            print(f"\n📤 上传图片到 RunningHub...")
            customer_rh_url = rh_client.upload_image(customer_image_path)
            
            # RESULT_GUARD_V1: 参考图必达（上方已拦截无参考图），不再用客户原图冒充
            if not reference_image_path or not os.path.exists(reference_image_path):
                return None, {"success": False, "code": "REFERENCE_IMAGE_REQUIRED",
                              "error": "参考图读取失败，本次未扣费。请重新上传一张发型参考图后再生成。"}
            reference_rh_url = rh_client.upload_image(reference_image_path)

            # Step 3: 提交任务
            # HAIR_REVIEW_V1：词典命中时提示词补判别正向+负面约束，
            # 不只用 description 原文（防板寸/平头等易混款被生成偏）。
            prompt = description
            try:
                from hairstyle_review import enrich_prompt
                prompt, _spec_name = enrich_prompt(description)
                if _spec_name:
                    print(f"HAIR_REVIEW_V1 generator_prompt_enriched spec={_spec_name}")
            except Exception as _e:  # 会审模块异常不阻断生成，退回原文
                print(f"HAIR_REVIEW_V1 degrade stage=generator_prompt error={_e}")
            task_id = rh_client.generate_hairstyle(
                portrait_url=customer_rh_url,
                hairstyle_url=reference_rh_url,
                long_hair=_derive_long_hair(description),
                prompt=prompt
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
            raw=str(e)
            print(f"GEN_FIX_V1 generate failed error={raw}")
            if "RUNNINGHUB_KEY_INVALID" in raw or "API Key不存在" in raw:
                msg="生成服务配置异常（RunningHub Key失效），本次未扣费。请稍后再试。"
                code="RUNNINGHUB_KEY_INVALID"
            elif "timeout" in raw.lower() or "下载失败" in raw:
                msg="图片下载超时，本次未扣费。请检查网络后重试。"
                code="DOWNLOAD_TIMEOUT"
            else:
                msg="发型生成失败，本次未扣费。请换一张照片或稍后重试。"
                code="GENERATE_FAILED"
            return None, {"success": False, "error": msg, "message": msg, "code": code}
