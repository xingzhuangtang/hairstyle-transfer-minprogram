# 小程序图标说明

此目录用于存放小程序图片资源。

## 需要的图标文件

### tabBar图标（必需）
- images/icons/home.png - 首页图标（未选中）
- images/icons/home-active.png - 首页图标（选中）
- images/icons/profile.png - 我的图标（未选中）
- images/icons/profile-active.png - 我的图标（选中）

### 页面图标（可选，建议添加）
- images/icons/logo.png - Logo
- images/icons/default-avatar.png - 默认头像
- images/icons/wechat.png - 微信图标
- images/icons/phone.png - 手机图标
- images/icons/code.png - 验证码图标
- images/icons/upload.png - 上传图标
- images/icons/close.png - 关闭图标
- images/icons/arrow-down.png - 下拉箭头
- images/icons/arrow-right.png - 右箭头
- images/icons/vip.png - 会员徽章
- images/icons/history.png - 历史记录图标
- images/icons/consumption.png - 消费记录图标
- images/icons/recharge.png - 充值图标
- images/icons/member.png - 会员图标
- images/icons/about.png - 关于图标
- images/icons/settings.png - 设置图标
- images/icons/success.png - 成功图标
- images/icons/download.png - 下载图标
- images/icons/check.png - 对勾图标

### 可复用资产
- images/icons/robot.png - 橙色机器人图标（25KB）
  - 用于：AI生成进度条动画、短剧主角生成进度指示
  - 风格：扁平化橙色机器人，适合 AI 相关功能
  - 复用示例：
    ```html
    <!-- WXML -->
    <image class="robot-icon" src="/images/icons/robot.png" mode="aspectFit"></image>
    ```
    ```css
    /* WXSS */
    .robot-icon {
      width: 120rpx;
      height: 120rpx;
      animation: robotBounce 1s ease-in-out infinite;
    }
    @keyframes robotBounce {
      0%, 100% { transform: translateY(0); }
      50% { transform: translateY(-10rpx); }
    }
    ```

## 临时解决方案

由于这是开发阶段，您可以：
1. 使用纯色占位图
2. 从微信小程序官方示例中获取图标
3. 使用图标字体库（如 iconfont）
4. 在微信开发者工具中使用"编译"时，缺失的图标会显示默认样式

## 注意事项

- tabBar图标建议尺寸：81px * 81px
- 页面图标建议尺寸：48px * 48px
- 图标格式：PNG（支持透明背景）
- 文件大小：每个图标不超过 40KB
