#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿里云头发分割模块
使用SegmentHair API提取头发区域，返回透明背景的头发图
"""

import os
import requests
import numpy as np
import cv2

from secure_download import (  # SEC_FILE_V1
    IMAGE_MAX_BYTES, SafeDownloadError, safe_download_to_file)
from alibabacloud_imageseg20191230.client import Client as ImagesegClient
from alibabacloud_tea_openapi import models as open_api_models
from alibabacloud_imageseg20191230 import models as imageseg_models
from alibabacloud_tea_util import models as util_models


class HairSegmentation:
    """头发分割类"""
    
    def __init__(self):
        """初始化头发分割服务"""
        # 从环境变量获取AccessKey
        access_key_id = os.environ.get('ALIBABA_CLOUD_ACCESS_KEY_ID')
        access_key_secret = os.environ.get('ALIBABA_CLOUD_ACCESS_KEY_SECRET')
        
        if not access_key_id or not access_key_secret:
            raise ValueError("未设置阿里云AccessKey环境变量")
        
        # 创建配置
        config = open_api_models.Config(
            access_key_id=access_key_id,
            access_key_secret=access_key_secret,
            endpoint='imageseg.cn-shanghai.aliyuncs.com'
        )
        
        # 创建客户端
        self.client = ImagesegClient(config)
        
        print("✅ 头发分割服务初始化成功")
        print(f"   AccessKey ID: {access_key_id[:10]}...")
        print(f"   地域: cn-shanghai")
    
    def segment_hair(self, image_url, max_retries=3):
        """
        分割头发（带重试机制）
        
        Args:
            image_url: 图像URL地址（必须是公网可访问的URL）
            max_retries: 最大重试次数
        
        Returns:
            dict: {
                'success': bool,
                'hair_url': str,  # 透明背景的头发图URL
                'width': int,
                'height': int,
                'x': int,
                'y': int,
                'message': str
            }
        """
        import time
        
        for attempt in range(max_retries):
            try:
                print("\n" + "="*60)
                print(f"🚀 开始头发分割 (尝试 {attempt + 1}/{max_retries})")
                print("="*60)
                print(f"\n📋 输入图像: {image_url[:80]}...")
                
                # 创建请求
                request = imageseg_models.SegmentHairRequest(
                    image_url=image_url
                )
                
                # 增加超时时间到60秒
                runtime = util_models.RuntimeOptions()
                runtime.read_timeout = 60000  # 60秒
                runtime.connect_timeout = 30000  # 30秒
                
                # 调用API
                print("\n📤 调用SegmentHair API...")
                print("   超时设置: 读取60秒,连接30秒")
                response = self.client.segment_hair_with_options(request, runtime)
                
                # 解析结果
                if response.body.data and response.body.data.elements:
                    element = response.body.data.elements[0]
                    
                    result = {
                        'success': True,
                        'hair_url': element.image_url,
                        'width': element.width,
                        'height': element.height,
                        'x': element.x,
                        'y': element.y,
                        'message': '头发分割成功'
                    }
                    
                    print("\n✅ 头发分割成功!")
                    print(f"   头发图URL: {result['hair_url'][:80]}...")
                    print(f"   尺寸: {result['width']}x{result['height']}")
                    print(f"   位置: ({result['x']}, {result['y']})")
                    print("\n" + "="*60)
                    
                    return result
                else:
                    return {
                        'success': False,
                        'message': 'API返回数据为空'
                    }
            
            except Exception as e:
                error_msg = f"头发分割失败: {str(e)}"
                print(f"\n❌ {error_msg} (尝试 {attempt + 1}/{max_retries})")
                print("="*60)
                
                # 如果不是最后一次尝试，等待后重试
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 指数退避：2, 4, 8秒
                    print(f"   等待 {wait_time} 秒后重试...")
                    time.sleep(wait_time)
        
        return {
            'success': False,
            'message': f'头发分割最终失败，已重试{max_retries}次'
        }
    
    def download_hair_image(self, hair_url, save_path, max_retries=5):
        """
        下载头发图像（带重试机制）
        
        Args:
            hair_url: 头发图URL
            save_path: 保存路径
            max_retries: 最大重试次数
        
        Returns:
            bool: 是否成功
        """
        import time
        
        for attempt in range(max_retries):
            try:
                print(f"\n💾 下载头发图像 (尝试 {attempt + 1}/{max_retries})...")
                print(f"   URL: {hair_url[:80]}...")
                print(f"   保存到: {save_path}")
                
                # SEC_FILE_V1 阿里云提取图白名单安全下载落盘（限大小/类型）
                _written = safe_download_to_file(
                    hair_url, save_path, max_bytes=IMAGE_MAX_BYTES,
                    timeout=(10, 120), kind="image")
                if _written == 0:
                    raise ValueError("服务器返回空内容")
                print(f"   预期大小: {_written/1024:.1f}KB")
                
                # 验证文件
                if not os.path.exists(save_path):
                    raise ValueError("文件保存失败")
                
                file_size = os.path.getsize(save_path) / 1024  # KB
                if file_size < 1:  # 小于1KB的文件可能是错误的
                    raise ValueError(f"文件大小异常: {file_size:.1f}KB")

                # RESULT_GUARD_V1 空白/alpha 检测统一走 image_guard
                # （补原逻辑解码失败 None 直接放行、透明图不查 alpha 覆盖率）
                from image_guard import validate_image_result
                _ok, _reason, _stats = validate_image_result(
                    save_path, service_type="hair_segment", require_alpha=True)
                if not _ok:
                    raise ValueError(f"提取结果无效（{_reason}, {_stats}）")

                print(f"✅ 头发图像下载成功")
                print(f"   文件大小: {file_size:.1f}KB")
                print(f"   保存路径: {save_path}")

                return True
            
            except SafeDownloadError as e:
                print(f"SEC_FILE_V1 下载被拦截: {e}")
                return False  # 白名单拦截不重试
            except Exception as e:
                print(f"❌ 下载失败 (尝试 {attempt + 1}/{max_retries}): {str(e)}")
                
                # 如果文件存在，删除它
                if os.path.exists(save_path):
                    try:
                        os.remove(save_path)
                    except:
                        pass
                
                # 如果不是最后一次尝试，等待后重试
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 指数退避：2, 4, 8秒
                    print(f"   等待 {wait_time} 秒后重试...")
                    time.sleep(wait_time)
        
        print(f"❌ 下载头发图像最终失败")
        return False


def test_hair_segmentation():
    """测试头发分割功能"""
    print("\n" + "="*60)
    print("测试头发分割功能")
    print("="*60)
    
    try:
        # 创建头发分割器
        segmenter = HairSegmentation()
        
        # 测试图像URL（需要替换为实际的图像URL）
        test_url = "https://hair-transfer-bucket.oss-cn-shanghai.aliyuncs.com/test/sample.jpg"
        
        # 分割头发
        result = segmenter.segment_hair(test_url)
        
        if result['success']:
            print("\n✅ 测试成功!")
            print(f"   头发图URL: {result['hair_url']}")
            
            # 下载头发图像
            save_path = "static/test_hair.png"
            segmenter.download_hair_image(result['hair_url'], save_path)
        else:
            print(f"\n❌ 测试失败: {result['message']}")
    
    except Exception as e:
        print(f"\n❌ 测试异常: {str(e)}")


if __name__ == '__main__':
    test_hair_segmentation()
