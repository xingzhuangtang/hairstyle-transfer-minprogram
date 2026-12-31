# 发型迁移微信小程序 💇‍♂️

基于 AI 技术的微信小程序发型迁移应用，支持发型虚拟试戴、素描风格转换、AI 短剧生成等功能。

[![Version](https://img.shields.io/badge/version-V1.26.0-blue)](https://github.com/xingzhuangtang/hairstyle-transfer-minprogram)
[![Security Audit](https://img.shields.io/badge/security-audited-green)](docs/SECURITY_AUDIT.md)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![WeChat](https://img.shields.io/badge/platform-WeChat-07c160)](https://developers.weixin.qq.com/miniprogram/dev/framework/)

---

## 📖 项目简介

本项目是一个基于 AI 技术的发型虚拟试戴应用，用户可以通过上传照片体验不同发型效果。主要功能包括：

- 从照片中提取发型轮廓
- 将发型虚拟试戴到目标照片
- AI 生成素描风格效果
- 通过文字描述生成新发型
- 生成 AI 短剧视频

项目采用微信小程序 + Flask 后端架构，集成阿里云 AI 服务，实现完整的图像处理流水线。

---

## ✨ 功能特性

### 核心功能

- 🎨 **发型提取** - 基于阿里云头发分割 API，从照片中提取发型轮廓
- 💫 **发型迁移** - 基于阿里云人脸融合 API，将发型虚拟试戴到目标照片
- 🎭 **素描转换** - 基于百炼 API，AI 生成素描风格效果（铅笔/动漫/水墨/淡彩）
- ✨ **一句话生成发型** - 上传照片 + 文字描述，AI 自动生成新发型
- 🎬 **AI 短剧主角** - 新发型出演短剧视频，支持多主题、多语言配音
- 🔍 **图像分析** - 脸型分析和发型分析，自动朗读分析结果

### 技术特性

- 🌐 **国际化支持** - 中文/英文双语界面，运行时切换语言
- 💬 **在线客服** - 实时聊天系统，支持企业微信通知
- 📝 **客户留言** - 留言自动通知企业微信，管理员可快捷回复
- 🔐 **HMAC 签名验证** - 企业微信回复 token 防伪造

### 缓存优化

- 扫描结果按图片内容哈希缓存，相同照片命中不调用模型
- 生成结果缓存（一句话/迁移/提取/素描/手绘视频）
- 朗读结果按文本缓存

### 隐私保护

- 内置发型参考图自动脸部打码
- 客户上传参考图入池前打码脱敏
- 真实参考图不提交到版本控制

### 安全设计

- 支付回调签名验证
- 文件上传防路径遍历
- 代理端点域名白名单防 SSRF
- subprocess 调用防命令注入
- 验证码限流防暴力破解
- session_key 服务端缓存
- 日志脱敏处理

### 自愈系统

- **感知层** - 环境监控（CPU/内存/磁盘/Redis/DB）、异常捕捉、企业微信告警
- **自愈层** - 5 个自动修复器（Redis/DB/内存/磁盘/慢查询）、审批流管理
- **进化层** - 防御规则引擎、健康评分、趋势分析、风险预测
- **监控面板** - 小程序端 4 Tab 监控页面

### 账号体系

- 设备 ID 自动生成（基于设备型号哈希）
- 游客 → 注册用户，设备 ID 始终不变
- 开发者/实验/客户账号隔离
- 前端请求自动携带 X-Device-ID

### 历史记录

- 成对图片展示（原图 + 效果）
- 过期倒计时显示
- 图片下载保存到相册
- 合并图片保存
- 自动清理过期记录

---

## 🏗 技术架构

```
┌─────────────────┐         ┌─────────────────┐
│   微信小程序     │  HTTPS  │  Flask 后端      │
│  (miniprogram/) │ ←────→  │  (backend/)     │
└─────────────────┘         └────────┬────────┘
                                      │
         ┌────────────────────────────┼────────────────────────────┐
         │                            │                            │
         ▼                            ▼                            ▼
   ┌───────────┐              ┌───────────┐              ┌───────────┐
   │   MySQL   │              │   Redis   │              │阿里云 API  │
   │  数据库    │              │   缓存    │              │AI 服务     │
   └───────────┘              └───────────┘              └───────────┘
```

### 技术栈

**前端 (微信小程序)**
- 微信小程序原生框架
- JavaScript / WXML / WXSS

**后端**
- Python 3.8+
- Flask Web 框架
- SQLAlchemy ORM
- Redis 缓存

**AI 服务**
- 阿里云头发分割 API
- 阿里云人脸融合 API
- 百炼素描转换 API
- RunningHub 短剧生成 API

---

## 📦 快速开始

### 环境要求

- Python 3.8+
- MySQL 5.7+
- Redis 5.0+
- 微信小程序开发者工具

### 后端部署

1. **克隆项目**
```bash
git clone https://github.com/xingzhuangtang/hairstyle-transfer-minprogram.git
cd hairstyle-transfer-minprogram/backend
```

2. **安装依赖**
```bash
pip install -r requirements.txt
```

3. **配置环境变量**
```bash
cp .env.example .env
# 编辑 .env 文件，填入真实配置
```

4. **初始化数据库**
```bash
python init_db.py
```

5. **启动服务**
```bash
python app.py
# 访问 http://localhost:5003
```

### 前端部署

1. **打开微信开发者工具**
2. **导入项目** - 选择 `miniprogram/` 目录
3. **配置域名** - 在 `utils/constants.js` 中设置 API 地址
4. **编译运行**

---

## 📁 项目结构

```
hairstyle-transfer-minprogram/
├── backend/                    # Flask 后端
│   ├── app.py                 # 应用入口
│   ├── api.py                 # API 路由
│   ├── models.py              # 数据模型
│   ├── config.py              # 配置管理
│   ├── auth.py                # 认证服务
│   ├── hair_service.py        # 发型服务
│   ├── aliyun_hair_transfer_fixed.py  # AI 服务
│   ├── self_healing/          # 自愈系统
│   │   ├── collector.py       # 环境监控
│   │   ├── probe.py           # 异常探针
│   │   ├── fixer.py           # 自动修复
│   │   ├── defense_rule.py    # 防御规则
│   │   └── evolution.py       # 进化分析
│   ├── requirements.txt       # Python 依赖
│   ├── .env.example           # 环境变量模板
│   └── migrate_*.py           # 数据库迁移脚本
├── miniprogram/               # 微信小程序
│   ├── pages/                 # 页面
│   │   ├── index/             # 首页
│   │   ├── history/           # 历史记录
│   │   ├── ai-hairstyle/      # AI 发型生成
│   │   ├── drama-history/     # 短剧历史
│   │   ├── chat/              # 在线客服
│   │   └── monitor/           # 系统监控
│   ├── components/            # 自定义组件
│   ├── i18n/                  # 国际化
│   ├── utils/                 # 工具函数
│   └── api/                   # API 封装
└── docs/                      # 文档
```

---

## 🔐 安全说明

### 安全审查

项目已通过 **STRIDE 威胁模型分析** 和 **全面代码安全扫描**。

关键安全设计：
- 支付回调签名验证
- 文件上传防路径遍历
- 域名白名单防 SSRF
- subprocess 防命令注入
- 日志脱敏处理

详见：[安全审查报告](docs/SECURITY_AUDIT.md)

### 敏感信息保护

以下文件**不能**提交到 Git：

```bash
backend/.env                    # 环境变量（含 API 密钥）
backend/certs/wechat/*.pem      # 支付证书
backend/private.key             # 私钥文件
backend/debug_config.py         # 开发者本地配置
backend/static/uploads/         # 用户上传文件
backend/logs/                   # 日志文件
```

---

## 📋 配置说明

### 环境变量（.env）

```bash
# 阿里云 API 配置
ALIBABA_CLOUD_ACCESS_KEY_ID=your_key_id
ALIBABA_CLOUD_ACCESS_KEY_SECRET=your_secret
DASHSCOPE_API_KEY=your_dashscope_key

# 数据库配置
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password
MYSQL_DATABASE=hairstyle_transfer

# Redis 配置
REDIS_HOST=localhost
REDIS_PORT=6379

# JWT 配置
JWT_SECRET_KEY=your_secret_key
```

完整配置参考：[backend/.env.example](backend/.env.example)

---

## 🧪 测试

```bash
cd backend

# 综合测试
python test_comprehensive.py

# 专项测试
python test_ai_services.py
python test_security.py
```

---

## 📄 许可证

MIT License

---

## 🤝 贡献

欢迎提交 Issue 和 Pull Request！

---

## 🙏 感谢

本项目由以下工具驱动开发：

- **Powered by QoderCLI**
- **Powered by Claude Code CLI**

---

## 📞 联系方式

- GitHub: [@xingzhuangtang](https://github.com/xingzhuangtang)
- 项目仓库：[hairstyle-transfer-minprogram](https://github.com/xingzhuangtang/hairstyle-transfer-minprogram)

### 微信联系

扫一扫添加微信，有问题随时沟通：

<img src="docs/images/wechat-contact.png" alt="微信联系方式" width="250">

---

## ☕ 请作者喝杯咖啡

如果觉得这个项目对你有帮助，欢迎打赏支持：

<img src="docs/images/wechat-tip.png" alt="微信打赏" width="250">

---

## 📊 项目状态

- ✅ 核心功能已完成（发型迁移、素描转换、AI 短剧）
- ✅ 自愈系统三阶段闭环已完成
- ✅ 国际化支持（中文/英文双语）
- ✅ 全面代码安全扫描完成
- 🚧 持续优化中

---

## 📝 更新日志

### V1.26.0 (2026-12-31)
- 红蓝光扫描分析 + 自动朗读
- 短剧主题仓库，支持搜索和随机剧情
- 全项目缓存优化
- 内置参考图自动打码保护隐私
- UI 统一优化
- 多项安全加固

### V1.25.0 (2026-12-22)
- 退款系统重构（原子执行、幂等设计）
- 实验账号系统（快照机制、安全隔离）
- 注册赠送防重（条件更新）
- 接口限流和权限校验
- JWT 有效期优化
- 日志脱敏处理

### V1.24.7 (2026-12-21)
- 热门发型自定义功能
- 全面代码安全扫描
- 虚拟支付回调修复

### V1.24.3 (2026-10-26)
- 设置页面增强
- 国际化翻译修复
- L3 深度安全扫描通过

### V1.20 (2026-10-11)
- 自愈系统智能决策链升级
- 修复器评分算法优化
- 规则引擎多路匹配

### v5.4 (2026-06-16)
- 自愈系统 Phase 2+3
- 自动修复引擎（5 个修复器）
- 防御规则引擎
- 进化分析引擎
- STRIDE 安全审查通过

### v5.3 (2026-06-10)
- 支付回调统一路由
- 财务记录完善
- 部署脚本优化
- STRIDE 威胁模型分析完成

---

*最后更新：2026-12-31*
