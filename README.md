# 发型迁移微信小程序 💇‍♂️

基于 AI 技术的微信小程序发型迁移应用，支持发型虚拟试戴、素描风格转换等功能。

[![Version](https://img.shields.io/badge/version-V1.26.0-blue)](https://github.com/xingzhuangtang/hairstyle-transfer-minprogram)
[![Security Audit](https://img.shields.io/badge/security-audited-green)](docs/SECURITY_AUDIT.md)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![WeChat](https://img.shields.io/badge/platform-WeChat-07c160)](https://developers.weixin.qq.com/miniprogram/dev/framework/)

---

## ✨ 功能特性

### 核心功能

- 🎨 **发型提取** - 从照片中提取发型轮廓
- 💫 **发型迁移** - 将发型虚拟试戴到目标照片
- 🎭 **素描转换** - AI 生成素描风格效果
- ✨ **一句话生成发型** - 上传照片 + 描述/发型库点选，AI 自动生成新发型；194 款发型库 + 30 色色彩卡，支持置顶、搜索、自定义
- 🎬 **AI 短剧主角** - 新发型出演 6 秒短剧，77 个剧情主题仓库，默认精选 10 个，支持抽卡换一批、搜索；同主题每次随机剧情与台词，中文普通话/英语配音
- 🔍 **红蓝光扫描分析** - 客户照蓝光脸型分析、发型参考图红光发型分析，免费不消耗发丝；分析完成自动朗读（小豆子音色），关键修饰句自动填入生成描述
- 💰 **虚拟货币** - 发丝系统（剪刀卡槽/梳子卡槽）
-  **会员系统** - VIP 会员享会员专享价（99 元/年，赠送 1000 梳子发丝）
- 📱 **微信虚拟支付** - 全平台统一使用微信官方虚拟支付

### 商业化功能

- ✅ 游客赠送 176 发丝（2 次），新用户注册再赠送 264 发丝（3 次），共免费 5 次
- ✅ 余额不足不自动赠送（无续赠），引导充值/注册/开通会员
- ✅ VIP 会员历史记录保存 45 天，过期自动删除
- ✅ 会员到期自动降级和提醒
- ✅ 完整的用户协议和隐私政策

### 国际化

- 🌐 **多语言支持** - 中文/英文双语界面，运行时切换语言

### 客服与消息系统

- 💬 **在线客服** - 实时聊天（消息轮询），支持未读角标提醒
- 📝 **客户留言** - 留言自动通知企业微信，管理员可在企业微信内快捷回复
- 🔔 **统一未读角标** - 客服回复 + 留言处理状态合并计数
- 🔐 **HMAC 签名验证** - 企业微信回复 token 防伪造，支持过期检查

### 退款与风控

- 🛡️ **退款权限控制** - 默认隐藏"退款申请"，管理员可按用户单独授权
- 🔄 **退款自动扣回发丝** - 退款审批后自动扣除对应发丝
- 📋 **退款审批流程** - 企业微信审批 + 财务流水记录

### 推广与商业化

- 🎁 **推广三层** - 拉新绑手机号双方各得 176 发丝；朋友充值/会员推广者得实付 5% 现金佣金，满 10 元可提；理发师店家专属码得实付 5%，满 100 元可提；退款扣回
- 🏆 **微信虚拟支付** - 全平台统一使用微信官方虚拟支付（充值/会员购买）

### 缓存与成本
- ✅ 扫描按图片内容哈希缓存，相同照片重传命中不调模型；朗读按文本缓存
- ✅ 生成结果库（一句话/迁移/提取/素描/手绘视频/立体展示）：相同输入命中给旧结果、正常扣费、不调 API；点“再次生成”绕过缓存出新图
- ✅ 短剧保持随机不缓存结果，剧情台词每次不同

### 隐私与参考图
- ✅ 内置发型参考图自动脸部打码（保护刘海/鬓角轮廓），放图后监听自动处理，生成前兜底复检，未打码不入池
- ✅ 客户生成图片不打码；客户上传参考图入池前打码脱敏
- ✅ 真实参考图不进 GitHub，只存服务器私有目录

### 安全修复（2026-12-30/31）
- ✅ 堵钱：发货原子抢占防双倍到账、真实回调验签、提现预扣对账、佣金/退款扣回失败不回滚记待补偿
- ✅ 堵入口：验证码限流锁定、session_key 服务端缓存不下发、日志脱敏
- ✅ 堵文件：安全下载防 SSRF、路径穿越 containment、上传登录限流、短剧预扣并发上限、扫描成本限流
- ✅ 全仓橙色 UI（橙边机器人视觉）、图片视频完整进框不裁切、图标压缩、正式版日志关闭

### 自愈系统（三阶段闭环）

- 🔍 **Phase 1 感知层** — 环境监控打点（CPU/内存/磁盘/Redis/DB）、异常捕捉锁定、企业微信告警通知
- 🔧 **Phase 2 自愈层** — 5 个自动修复器（Redis/DB/内存/磁盘/慢查询）、内部审批流（低风险自动执行，中高风险需审批）
- 🧬 **Phase 3 进化层** — 防御规则引擎（title_contains/regex/source_module/frequency 模式匹配）、进化分析引擎（健康评分 0-100、趋势分析、风险预测）
- 📊 **监控面板** — 小程序端 4 Tab 监控页面（告警列表/系统健康/自动修复/进化分析）

### 账号体系（设备 ID 贯穿全生命周期）

- ✅ 设备 ID 自动生成（基于设备型号哈希，永不改变）
- ✅ 游客 → 注册用户 → VIP 会员，设备 ID 始终不变
- ✅ 一个手机号一个账号；游客可先体验，充值/提现/推广等钱功能需绑定手机号
- ✅ 开发者/实验/客户账号隔离，生产环境特权开关强制关闭
- ✅ 前端请求自动携带 X-Device-ID 请求头
- ✅ 通过设备 ID 可追溯用户完整生命周期数据

### 历史记录增强

- ✅ 成对图片展示（原图 + 素描效果）
- ✅ 过期倒计时（剩余天数/小时，4 色状态提示）
- ✅ 图片下载保存到手机相册
- ✅ 合并图片保存（原图+素描拼接）
- ✅ 手动删除历史记录（同时清理图片文件）
- ✅ 自动清理过期记录（定时任务每天凌晨执行）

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

**支付**
- 微信虚拟支付（wx.requestVirtualPayment）
- 微信支付 API v3（备用）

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
│   ├── payment_service.py     # 支付服务
│   ├── financial_service.py   # 财务流水服务
│   ├── account_service.py     # 账户服务（发丝赠送、余额管理）
│   ├── virtual_payment_service.py  # 微信虚拟支付
│   ├── hair_service.py        # 头发服务
│   ├── member_service.py      # 会员服务
│   ├── chat_service.py        # 在线客服服务
│   ├── chat_notifier.py       # 企业微信通知
│   ├── refund_service.py      # 退款服务
│   ├── referral_service.py    # 推广返佣服务
│   ├── wechat_pay.py          # 微信支付 SDK
│   ├── aliyun_hair_transfer_fixed.py  # AI 服务
│   ├── self_healing/          # 自愈系统
│   │   ├── __init__.py        # 模块初始化（Phase 1/2/3）
│   │   ├── collector.py       # 环境监控打点
│   │   ├── probe.py           # 异常捕捉探针
│   │   ├── alert_manager.py   # 告警管理
│   │   ├── fixer.py           # 自动修复引擎（5 个修复器）
│   │   ├── approval.py        # 审批流管理
│   │   ├── defense_rule.py    # 防御规则引擎
│   │   ├── evolution.py       # 进化分析引擎
│   │   ├── wecom_bot.py       # 企业微信通知
│   │   ├── models.py          # 数据模型（告警/修复/审批/规则）
│   │   ├── api.py             # 监控 API（13+ 端点）
│   │   └── config.py          # 配置管理
│   ├── requirements.txt       # Python 依赖
│   ├── .env.example           # 环境变量模板
│   ├── deploy.sh              # 生产部署脚本
│   ├── migrate_*.py           # 数据库迁移脚本
│   ├── test_*.py              # 测试脚本
│   └── docs/                  # 文档
├── miniprogram/               # 微信小程序
│   ├── pages/                 # 页面
│   │   ├── index/             # 首页
│   │   ├── login/             # 登录页
│   │   ├── profile/           # 个人中心
│   │   ├── balance/           # 余额充值
│   │   ├── member/            # 会员中心
│   │   ├── history/           # 历史记录
│   │   ├── chat/              # 在线客服
│   │   ├── message/           # 客户留言
│   │   ├── refund/            # 退款申请
│   │   ├── referral/          # 推广中心（我的惊喜）
│   │   ├── consumption/       # 消费记录（发丝消费+银两流水）
│   │   ├── about/             # 关于页面
│   │   ├── monitor/           # 系统监控（4 Tab：告警/健康/修复/进化）
│   │   └── legal/             # 协议页面
│   ├── i18n/                  # 国际化（中文/英文）
│   ├── utils/                 # 工具函数
│   ├── api/                   # API 封装
│   └── app.js                 # 小程序入口
└── docs/                      # 文档
    ├── SECURITY_AUDIT.md      # 安全审查报告
    ├── chat-system-design.md  # 聊天系统设计文档
    └── commercial_deployment_review.md  # 商业化部署审查
```

---

## 🔐 安全说明

### 安全审查

项目已通过 **STRIDE 威胁模型分析** 和 **全面代码安全扫描**，覆盖支付回调、账户管理、部署脚本、自愈系统、API 端点等核心模块。

**最近扫描结果（2026-12-21）**：
- Critical: 0 个
- High: 2 个（已制定修复方案）
- Medium: 5 个
- Low: 6 个

**历史审查记录**：
- 2026-06-10：支付回调、账户管理、部署脚本审查
- 2026-06-16：自愈系统 Phase 2+3 审查（自动修复/审批流/防御规则/进化分析）
- 2026-12-21：全面代码安全扫描（SQL 注入、命令注入、XSS、认证授权、敏感信息泄露等 10 个维度）

关键安全设计：
- 微信支付回调经签名验证后路由，订单处理函数二次验证订单存在性
- 所有财务操作（充值、赠送、退款）均写入 `financial_records` 表，完整审计追踪
- 所有免费/赠送发丝统一进入**梳子卡槽**（`comb_hairs`），与充值发丝（剪刀卡槽）分离管理
- 文件上传使用 `werkzeug.utils.secure_filename` 防止路径遍历
- 代理端点实施域名白名单防止 SSRF 攻击
- 所有 subprocess 调用使用列表参数（非 shell=True）防止命令注入

### 待修复安全问题

**High 级别**：
1. `/api/proxy/video` 端点缺少认证 - 需添加身份验证或严格限流
2. JWT 令牌有效期 30 天过长 - 建议缩短至 7 天并实现刷新令牌机制

**Medium 级别**：
1. 小程序 API 地址硬编码内网 IP - 建议改为环境配置
2. 小程序 API 使用 HTTP 而非 HTTPS - 生产环境需强制 HTTPS
3. `legal.wxml` 使用 `rich-text` 渲染 HTML - 需确保内容来源可信
4. 退款审批端点使用 token 认证而非会话认证 - 需加强 token 生成安全性
5. 启动日志打印部分 AccessKey ID - 建议移除所有密钥日志输出

详见：[安全审查报告](docs/SECURITY_AUDIT.md)

### 敏感信息保护

以下文件**绝对不能**提交到 Git：

```bash
backend/.env                    # 环境变量（含 API 密钥）
backend/certs/wechat/*.pem      # 微信支付证书
backend/certs/alipay/*.pem      # 支付宝证书
backend/private.key             # 私钥文件
backend/debug_config.py         # 开发者本地配置
backend/static/uploads/         # 用户上传文件
backend/logs/                   # 日志文件
```

### 推荐的安全实践

1. **生产环境配置**
   - 使用强密码和随机密钥
   - 启用 HTTPS
   - 限制数据库访问
   - 确保 `.env` 中企业微信配置完整

2. **API 密钥管理**
   - 使用环境变量存储
   - 定期轮换密钥
   - 不提交到版本控制

详见：[安全审查报告](docs/SECURITY_AUDIT.md)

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

# 微信支付配置
WECHAT_APP_ID=your_app_id
WECHAT_APP_SECRET=your_app_secret
WECHAT_MCH_ID=your_merchant_id
WECHAT_PAY_CERT_PATH=/path/to/cert.pem
WECHAT_PAY_KEY_PATH=/path/to/key.pem
WECHAT_PAY_API_V3_KEY=your_v3_key

# 企业微信配置（客户留言通知）
WECHAT_CORP_ID=your_corp_id
WECHAT_CORP_SECRET=your_corp_secret
WECHAT_AGENT_ID=your_agent_id

# JWT 配置
JWT_SECRET_KEY=your_secret_key

# 开发者模式（调试用）
DEVELOPER_MODE_ENABLED=false
DEVELOPER_ACCOUNTS=1,2,3
```

完整配置参考：[backend/.env.example](backend/.env.example)

---

## 🧪 测试

```bash
cd backend

# 综合测试（功能 + 安全，推荐）
python test_comprehensive.py

# 专项测试
python test_ai_services.py
python test_payment_gateways.py
python test_virtual_currency.py
python test_performance.py
python test_refund_flow.py
python test_pricing_rules.py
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

- ✅ 核心功能已完成（发型迁移、素描转换、支付、会员、客服、退款、推广）
- ✅ 自愈系统三阶段闭环已完成（感知 → 自愈 → 进化）
- ✅ 智能决策系统升级（多路评分 + 规则引擎优先）
- ✅ 服务定价调整完成（前后端同步）
- ✅ 国际化支持（中文/英文双语）
- ✅ 消费记录系统（发丝消费 + 银两流水）
- ✅ 全面代码安全扫描完成（0 Critical / 2 High / 5 Medium）
- 🚧 持续优化中

---

## 📝 更新日志

### V1.26.0 (2026-12-31)
- 红蓝光扫描分析 + 小豆子自动朗读，关键句自动填入描述
- 短剧 77 主题仓库：默认精选 10、抽卡、搜索、同主题随机剧情台词，中英配音
- 全项目缓存命中省 API 成本，再次生成绕过缓存
- 内置参考图脸部自动打码监听，真实图不进 GitHub
- 推广三层、橙色 UI 全仓统一、图片视频完整显示
- 安全修复：堵钱/堵入口/堵文件三组

### V1.25.0 (2026-12-22)

**退款系统重构 (REFUND_FIX_V1)**
- ✅ 订单绑定：申请必须关联真实订单，可退额 = min(申请额, 订单实付 - 已退累计)
- ✅ 通道分流：wechat 走 APIv3 自动退款；wechat_virtual/alipay/unionpay 转人工；developer/experiment 直接拒绝
- ✅ 原子执行：抢占 processing → 先扣回发丝/取消会员 → 调微信退款 → 失败回滚
- ✅ 幂等设计：refund_no 由申请 ID 派生，重复审批不双退
- ✅ 数据库扩展：refund_applications 新增 order_id/order_no/actual_refund_amount/hairs_deducted/refund_no 字段

**实验账号系统 (EXPERIMENT_V1)**
- ✅ 实验面板：个人页底部显示橙色实验面板，支持余额/身份快捷切换
- ✅ 快照机制：首次改动前自动保存状态，一键恢复；后端重启后恢复默认
- ✅ 身份切换：游客/注册/会员/过期会员，不解绑手机，赠送计数清零
- ✅ 安全隔离：纯环境变量控制，生产关闭后接口 404、面板消失

**注册赠送原子防重 (PROMISE_FIX_V1)**
- ✅ 条件 UPDATE：只有 registered_bonus_used_count=0 时才能成功，并发只有一个能领到
- ✅ 事务内发放：绑定手机流程同一事务内调用 register_user(commit=False)
- ✅ 游客限制：未绑手机的游客（user_type=guest）直接拒绝

**续赠功能下线 (OLD_COPY_FIX_V1)**
- ✅ 游客/会员 4 小时续赠任务移除，从 beat_schedule 中删除
- ✅ 接口兼容：check-guest-bonus/check-registered-bonus 返回引导而非发放
- ✅ 前端弹窗：余额不足时引导注册/充值/开通会员

**安全加固**
- ✅ proxy/video 添加 @login_required 和 30次/分钟限流
- ✅ JWT 有效期从 30 天缩短至 7 天，前端静默重登
- ✅ 删除 AccessKey ID 日志打印
- ✅ 退款审批接口添加 is_developer() 权限校验
- ✅ 实验快照添加大小限制（_EXPERIMENT_SNAPSHOT_MAX=10）
- ✅ 迁移脚本幂等性改造（先查 INFORMATION_SCHEMA）

**前端优化**
- ✅ 余额不足统一弹窗 (BALANCE_POPUP_V1)：showModal + actionSheet 多选项
- ✅ 发型库数据 (hairLibrary.js)：100+ 发型数据，支持别名匹配
- ✅ 分享工具 (share.js)：统一分享逻辑
- ✅ 国际化更新：en-US/zh-CN 翻译同步

**数据库迁移**
- ✅ payment_method ENUM 扩展：支持 developer/experiment
- ✅ consumption_records 唯一约束：(user_id, task_id, service_type) 防并发双扣
- ✅ refund_applications 字段扩展：order_id/order_no/actual_refund_amount/hairs_deducted/refund_no

### V1.24.7 (2026-12-21)

**游客模式福利规则调整**
- ✅ 取消余额不足自动赠送机制（已配置为 0）
- ✅ 游客登录不再自动赠送 100 发丝
- ✅ 游客赠送 176 发丝（2 次），新用户注册再赠送 264 发丝（3 次），共免费 5 次

**热门发型自定义功能**
- ✅ 支持用户添加/编辑/删除热门发型
- ✅ 默认显示机器人图标作为占位符
- ✅ 自定义发型数据持久化存储

**安全扫描与加固**
- ✅ 完成全面代码安全扫描（10 个维度：SQL 注入、命令注入、XSS、认证授权等）
- ✅ 扫描结果：0 Critical、2 High、5 Medium、6 Low
- ✅ 确认关键安全设计：支付回调签名验证、财务操作审计追踪、域名白名单防 SSRF
- ✅ 更新 README 安全说明，公开待修复问题清单

**前端支付成功通知**
- ✅ 添加前端支付成功通知接口测试
- ✅ 修复虚拟支付回调字段名不匹配问题

### V1.24.5 (2026-10-27)

**虚拟支付回调修复**
- ✅ 修复微信虚拟支付回调字段名不匹配问题（支持 PascalCase/camelCase/snake_case）
- ✅ 修复金额校验逻辑：Fee 字段缺失时不再阻断回调
- ✅ 修复 Status=0 时未识别为成功的问题
- ✅ 增加 PayInfo 嵌套数据解析支持
- ✅ 增加 Form-data 格式回调支持
- ✅ 修复 Decimal/float 类型比较错误
- ✅ 添加全面测试套件（30 个测试用例）
- ✅ 修复客户 15001190323 充值未到账问题

### V1.24.3 (2026-10-26)

**设置页面增强**
- ✅ 新增"用户识别 ID"显示：展示数据库中的用户 ID，方便锁定客户账号
- ✅ "用户 ID"更名为"设备 ID"：更准确反映其含义（前端生成的设备标识）
- ✅ 修复国际化翻译键：补充 `settings.title` 和 `settings.dbUserId` 翻译
- ✅ 英文翻译优化：`dbUserId` 译为 "Account ID" 以区分设备 ID
- ✅ 恢复意外删除的 `currentVipStatus` 翻译键
- ✅ 修复 JSON 文件末尾换行符问题
- ✅ L3 深度安全扫描通过，未发现安全问题

### V1.24.2 (2026-10-26)

**设置页面增强**
- ✅ 新增"用户识别 ID"显示区域
- ✅ "用户 ID"更名为"设备 ID"
- ✅ 修复国际化翻译键缺失问题

### V1.24.1 (2026-10-23)

**视频重新生成修复**
- ✅ 修复非 VIP 用户无法重新生成视频的问题（前端直接传递 result_url）
- ✅ 修复重新生成后显示错误人物/图片的问题（优先查询 combined 记录）
- ✅ 添加源文件验证：拒绝视频文件作为图片源
- ✅ 修复虚拟支付回调处理失败仍返回 SUCCESS 的问题
- ✅ 增强调度器补偿机制

### V1.20 (2026-10-11)

**智能决策系统升级**
- ✅ 自愈系统 Phase 2 智能决策链：规则引擎优先评估，修复器多路评分兜底
- ✅ 修复器评分算法：匹配度(60%) + 历史成功率(40%)，动态风险调整
- ✅ 规则引擎多路匹配：优先级(50%) + 历史命中(30%) + 模式精确度(20%) 综合评分
- ✅ 告警分发优化：从简单关键词匹配升级为多维度智能评分系统
- ✅ 文档优化：AGENTS.md 简化关键说明，便于快速理解

### V1.1 (2026-06-25)

**服务定价调整与前端优化**
- ✅ 服务定价更新：发型提取 20/10、发型迁移 40/20、素描转换 88/46、组合服务 88/46（普通/VIP）
- ✅ 前端价格动态化：首页消费价格从硬编码改为读取后端配置，VIP/普通用户显示不同价格
- ✅ 消费记录修复：修复发丝消费记录和银两消费记录接口 500 错误（补充 FinancialService 导入）
- ✅ 开发者模式财务记录：开发者模式虚拟支付操作自动记录财务流水
- ✅ 测试工具优化：改为重置用户状态（发丝余额+会员等级）而非删除用户，保留开发者身份等账户属性
- ✅ 开发者身份判断：profile 页面改用后端返回的 is_developer 字段，不再依赖前端缓存
- ✅ UI 优化：关于页面 Delta 标签改为 🔺 符号

### v5.5 (2026-06-22)

**微信虚拟支付合规化改造**
- ✅ 全平台统一使用微信虚拟支付（wx.requestVirtualPayment），移除普通微信支付代码路径
- ✅ 充值页面合规化：移除支付方式选择器，明确标注"微信虚拟支付"
- ✅ 会员页面合规化：按钮文字改为"虚拟支付开通/续费"
- ✅ 发丝描述优化：区分"剪刀发丝"（购买获得）和"梳子发丝"（充值赠送）
- ✅ 修复开发者模式下充值发丝加错卡槽问题（应加到剪刀卡槽）
- ✅ 修复开发者模式下会员续期不累计问题
- ✅ 通过微信审核

### v5.4 (2026-06-16)

**自愈系统 Phase 2+3**
- ✅ 自动修复引擎：5 个修复器（Redis/DB/内存/磁盘/慢查询），低风险自动执行，中高风险走审批
- ✅ 内部审批流：告警触发 → 创建审批 → 企微通知 → 开发者批准/拒绝 → 执行修复
- ✅ 防御规则引擎：支持 title_contains/regex/source_module/frequency 四种匹配模式，含冷却期机制
- ✅ 进化分析引擎：健康评分（0-100）、趋势分析（近 7 天 vs 前 7 天）、风险预测
- ✅ 监控面板扩展：小程序端从 2 Tab 扩展为 4 Tab（告警/健康/修复/进化）
- ✅ 新增 13 个 API 端点（修复/审批/防御规则/进化分析），均通过开发者权限校验
- ✅ 新增 3 张数据表：fix_executions、approval_records、defense_rules
- ✅ STRIDE 安全审查通过，未发现 Critical/High 级别漏洞

### v5.3 (2026-06-10)

**功能优化**
- ✅ 支付回调统一路由：支持充值和会员订单自动分发处理
- ✅ 财务记录完善：所有赠送发丝路径（注册、余额不足、游客、续赠）均记录财务流水
- ✅ 会员页到期时间：改为动态倒计时显示（剩余X天/小时）
- ✅ 历史记录页：头部固定显示"保留45天，到期自动清理"
- ✅ 合并图片修复：保持原始宽高比，不再强制压缩导致人脸变形

**运维改进**
- ✅ 部署脚本优化：修复 shell 语法问题，补充 10 个缺失文件，新增环境配置检查
- ✅ 企业微信配置：标记为生产环境必需，补充 SERVER_URL 配置项
- ✅ .gitignore 恢复：重新添加敏感文件忽略规则

**安全审查**
- ✅ STRIDE 威胁模型分析完成，未发现可利用漏洞
- ✅ 支付回调路由安全验证通过

### v5.2 (2026-06-06)

- ✅ 二维码保存功能优化
- ✅ 聊天记录系统完善
- ✅ 商业化部署审查

---

*最后更新：2026-12-22*
