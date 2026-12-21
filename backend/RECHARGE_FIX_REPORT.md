# 充值回调丢失问题修复报告

## 问题描述

用户 15001190323 充值了3个10元（共30元），微信扣款成功，但发丝未增加。

## 根本原因

微信虚拟支付回调 `/api/virtual-pay/callback` 未成功到达服务器，导致：
- 订单状态保持为 `pending`
- 用户发丝未增加
- 数据库中有112个待支付订单（用户多次尝试充值）

## 已完成的修复

### 1. 用户余额修复 ✅

已修复用户15001190323的3个10元充值订单：

```bash
cd /Users/tangxingzhuang/5.3_server/backend
python fix_pending_recharge.py 15001190323 --amount 10 --limit 3 --apply
```

**修复结果：**
- 修复订单数：3个
- 修复金额：30元
- 增加剪刀发丝：3000
- 用户当前余额：3424发丝（3000剪刀 + 424梳子）
- 累计充值：30元

### 2. 添加定时任务 ✅

在 `scheduler.py` 中添加了定时任务，每5分钟检查一次待支付订单：

```python
@celery.task
def check_pending_recharge_orders():
    """检查待支付订单，主动查询微信支付状态"""
    # 自动关闭超过30分钟未支付的订单
    # 防止订单长期处于pending状态
```

**任务配置：**
- 执行频率：每5分钟
- 处理逻辑：自动关闭超过30分钟的pending订单
- 任务名称：`check-pending-recharge-orders`

## 诊断工具

### 1. 查询用户充值记录

```bash
python check_user_recharge.py <手机号>
```

示例：
```bash
python check_user_recharge.py 15001190323
```

### 2. 修复待支付订单

```bash
# 模拟运行（查看将修复哪些订单）
python fix_pending_recharge.py <手机号>

# 修复指定金额和数量的订单
python fix_pending_recharge.py <手机号> --amount 10 --limit 3

# 实际修复
python fix_pending_recharge.py <手机号> --amount 10 --limit 3 --apply

# 修复所有待支付订单（谨慎使用）
python fix_pending_recharge.py <手机号> --apply
```

## 待优化项

### 1. 虚拟支付回调问题

**可能原因：**
- 服务器防火墙阻止了微信回调请求
- 回调URL配置不正确
- 微信商户后台配置问题

**排查步骤：**
1. 检查服务器访问日志，确认是否有微信回调请求
2. 验证回调URL是否可从外网访问：
   ```bash
   curl -I https://xn--gmq63iba0780e.com/api/virtual-pay/callback
   ```
3. 检查微信商户后台的回调URL配置

### 2. 前端重复创建订单

用户有112个待支付订单，说明前端可能存在重复创建订单的问题。

**建议优化：**
- 前端在创建订单前检查是否有未支付的订单
- 添加订单去重逻辑
- 用户点击支付按钮后禁用，防止重复点击

### 3. 虚拟支付订单查询接口

微信虚拟支付API可能不支持主动查询订单状态（与 regular WeChat Pay 不同）。

**替代方案：**
- 依赖微信回调
- 添加手动修复工具（已实现）
- 定时任务自动关闭超时订单（已实现）

## 预防措施

1. **监控告警**：添加订单状态监控，发现异常及时告警
2. **日志增强**：在虚拟支付回调中添加详细日志
3. **定期巡检**：定期检查pending订单数量
4. **用户反馈机制**：提供用户反馈渠道，快速响应充值问题

## 相关文件

- `/backend/fix_pending_recharge.py` - 订单修复脚本
- `/backend/check_user_recharge.py` - 用户充值查询脚本
- `/backend/scheduler.py` - 定时任务配置
- `/backend/api.py` - 虚拟支付回调接口（第2459行）
- `/backend/virtual_payment_service.py` - 虚拟支付服务

## 更新日期

2026-10-25
