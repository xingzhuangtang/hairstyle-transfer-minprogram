#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
头发丝消费服务
处理头发丝扣除、消费记录等逻辑
"""

import uuid
from datetime import datetime, timedelta
from flask import g
from sqlalchemy import func
from models import db, User, ConsumptionRecord, HistoryRecord
from config import PRICING_RULES, NORMAL_SERVICE_PRICING, VIP_SERVICE_PRICING


class HairService:
    """头发丝消费服务"""
    
    def __init__(self):
        self.pricing_rules = PRICING_RULES
    
    def get_pricing(self, user):
        """
        获取用户收费标准
        
        Args:
            user: User 对象
        
        Returns:
            dict: 收费标准
        """
        member_level = user.member_level
        
        # 检查会员是否过期
        if member_level == 'vip' and user.is_member_expired():
            member_level = 'normal'
        
        return self.pricing_rules.get(member_level, self.pricing_rules['normal'])
    
    def calculate_cost(self, user, service_type):
        """
        计算服务所需头发丝
        
        Args:
            user: User 对象
            service_type: 服务类型 (hair_segment, face_merge, sketch, combined)
        
        Returns:
            int: 所需头发丝数量
        """
        pricing = self.get_pricing(user)
        return pricing.get(service_type, 0)
    
    # ==================== CHARGE_ATOMIC_V1 ====================
    # 扣费原子化：条件 UPDATE 扣余额 + 消费记录 + 会员历史同一事务一次 commit；
    # 佣金检查在 commit 之后，失败只记日志、不回滚已成立的扣费。
    # consume_hairs 是事务边界：调用前 session 里未提交的改动会被 rollback
    # （旧实现是直接 commit 掉它们，调用方本就不能依赖与扣费同事务）。
    # 幂等靠 consumption_records 唯一约束 (user_id, task_id, service_type)，
    # 模型已声明，存量 MySQL 需执行 models.py 注释里的 ALTER 才真正生效。

    def _insufficient_balance_result(self, user, required_hairs, available):
        """CHARGE_ATOMIC_V1: 余额不足统一返回（保留 required/available/引导文案）。"""
        from account_service import AccountService
        account_service = AccountService()
        if getattr(user, 'user_type', None) == 'guest':
            guest_result = account_service.handle_guest_insufficient_balance(
                user, required_hairs) or {}
            return {
                'success': False,
                'error': guest_result.get('message', '余额不足'),
                'code': 'INSUFFICIENT_BALANCE',
                'action': guest_result.get('action'),
                'required': required_hairs,
                'available': available,
            }
        registered_result = account_service.handle_registered_insufficient_balance(
            user, required_hairs)
        result = {
            'success': False,
            'error': registered_result.get('message', '余额不足'),
            'vip_upgrade_message': registered_result.get('vip_upgrade_message'),
            'code': 'INSUFFICIENT_BALANCE',
            'required': required_hairs,
            'available': available,
        }
        if registered_result.get('annual_limit_reached'):
            result['annual_limit_reached'] = True
        return result

    def _remaining_balances(self, user_id):
        """重查最新两卡槽余额并结束只读事务，避免长挂旧快照。"""
        fresh = User.query.get(user_id)
        if fresh is None:
            db.session.rollback()
            return 0, 0
        scissor = fresh.scissor_hairs or 0
        comb = fresh.comb_hairs or 0
        db.session.rollback()
        return scissor, comb

    def _already_consumed_result(self, user_id, charges, existing_records):
        scissor, comb = self._remaining_balances(user_id)
        print(f"CHARGE_ATOMIC_V1 已扣费跳过重复扣: user_id={user_id}, "
              f"task_ids={[c['task_id'] for c in charges]}, "
              f"amount={sum(r.hairs_consumed for r in existing_records)}, "
              f"remaining_total={scissor + comb}")
        return {
            'success': True,
            'already_consumed': True,
            'task_id': charges[0]['task_id'],
            'hairs_consumed': sum(r.hairs_consumed for r in existing_records),
            'scissor_deducted': sum(r.scissor_deducted or 0 for r in existing_records),
            'comb_deducted': sum(r.comb_deducted or 0 for r in existing_records),
            'remaining_scissor': scissor,
            'remaining_comb': comb,
            'remaining_total': scissor + comb,
        }

    def consume_hairs(self, user, service_type, task_id=None, **kwargs):
        """
        消费头发丝（CHARGE_ATOMIC_V1 原子扣费）

        Args:
            user: User 对象（只取 id，内部按 id 重查最新余额/会员价）
            service_type: 服务类型
            task_id: 任务 ID（可选，同 task_id 成功记录幂等不重复扣）
            **kwargs: 其他参数（result_url, sketch_url 等）

        Returns:
            dict: {success, error, code, required, available,
                   scissor_deducted, comb_deducted, remaining_*}
        """
        return self._consume_atomic(user, [{
            'service_type': service_type,
            'task_id': task_id or str(uuid.uuid4()),
            'kwargs': kwargs,
        }])

    def consume_hairs_bundle(self, user, charges):
        """
        CHARGE_ATOMIC_V1: 多笔费用一笔原子扣总价（如手绘视频 视频费+综合费），
        但保留每笔独立消费记录/历史/佣金口径，任一环节失败整笔回滚，
        不会出现第一笔已扣、第二笔失败不退的半扣状态。

        charges: [{'service_type', 'task_id'(可选), 'kwargs'(可选)}, ...]
        """
        normalized = [{
            'service_type': c['service_type'],
            'task_id': c.get('task_id') or str(uuid.uuid4()),
            'kwargs': c.get('kwargs') or {},
        } for c in charges]
        return self._consume_atomic(user, normalized)

    def _consume_atomic(self, user, charges):
        from sqlalchemy.exc import IntegrityError

        user_id = getattr(user, 'id', None)
        if not user_id:
            return {'success': False, 'error': '用户不存在，扣费失败'}

        for attempt in range(1, 4):
            try:
                # 结束旧事务快照（MySQL RR 下 expire 也看不到新提交），
                # 再按 id 重查，拿最新余额与会员到期状态算价。
                db.session.rollback()
                fresh = User.query.get(user_id)
                if fresh is None:
                    db.session.rollback()
                    return {'success': False, 'error': '用户不存在，扣费失败'}
                db.session.expire(fresh)

                # 幂等先查：成功记录不重复扣；已退款/失败记录不许白交付
                existing_records = []
                pending = []
                for charge in charges:
                    record = ConsumptionRecord.query.filter_by(
                        user_id=user_id, task_id=charge['task_id'],
                        service_type=charge['service_type']).first()
                    if record is None:
                        pending.append(charge)
                    elif record.status == 'success':
                        existing_records.append(record)
                    else:
                        db.session.rollback()
                        print(f"CHARGE_ATOMIC_V1 消费记录已失效拒绝交付: "
                              f"user_id={user_id}, task_id={charge['task_id']}, "
                              f"service_type={charge['service_type']}, status={record.status}")
                        return {
                            'success': False,
                            'error': '该任务消费记录已退款或失效，请重新生成',
                            'code': 'CONSUMPTION_NOT_SUCCESS',
                        }
                if not pending:
                    return self._already_consumed_result(
                        user_id, charges, existing_records)

                # 按最新会员状态算价（过期会员走普通价）
                prices = [self.calculate_cost(fresh, c['service_type'])
                          for c in pending]
                if any(price <= 0 for price in prices):
                    db.session.rollback()
                    return {'success': False, 'error': '服务类型错误'}
                required_hairs = sum(prices)

                scissor_balance = fresh.scissor_hairs or 0
                comb_balance = fresh.comb_hairs or 0
                available = scissor_balance + comb_balance
                if available < required_hairs:
                    result = self._insufficient_balance_result(
                        fresh, required_hairs, available)
                    db.session.rollback()
                    print(f"CHARGE_ATOMIC_V1 余额不足拒绝扣费: user_id={user_id}, "
                          f"required={required_hairs}, available={available}")
                    return result

                # 剪刀优先分配到每笔记录，汇总成两卡槽扣法 a/b
                scissor_left = scissor_balance
                for charge, price in zip(pending, prices):
                    charge['_price'] = price
                    charge['_scissor'] = min(scissor_left, price)
                    charge['_comb'] = price - charge['_scissor']
                    scissor_left -= charge['_scissor']
                scissor_deducted = sum(c['_scissor'] for c in pending)
                comb_deducted = required_hairs - scissor_deducted

                # 先插入消费记录+会员历史（唯一约束在此挡并发同 task 重复扣，
                # 冲突时整事务回滚，余额 UPDATE 还没执行），再条件 UPDATE 扣余额，
                # 最后一次 commit：余额/记录/历史要么全成、要么全不成。
                for charge in pending:
                    db.session.add(ConsumptionRecord(
                        user_id=user_id,
                        task_id=charge['task_id'],
                        service_type=charge['service_type'],
                        hairs_consumed=charge['_price'],
                        scissor_deducted=charge['_scissor'],
                        comb_deducted=charge['_comb'],
                        status='success',
                        result_url=charge['kwargs'].get('result_url'),
                        sketch_url=charge['kwargs'].get('sketch_url'),
                    ))
                # 历史仅未过期会员（is_vip 口径）；视频类不进图片历史
                if fresh.is_vip():
                    for charge in pending:
                        if charge['service_type'] in ('drawing_video',
                                                      'drawing_video_creative'):
                            continue
                        already = HistoryRecord.query.filter_by(
                            user_id=user_id, task_id=charge['task_id'],
                            service_type=charge['service_type']).first()
                        if not already:
                            db.session.add(self._make_history_record(
                                user_id, charge['task_id'],
                                charge['service_type'], **charge['kwargs']))
                db.session.flush()

                updated = User.query.filter(
                    User.id == user_id,
                    func.coalesce(User.scissor_hairs, 0) >= scissor_deducted,
                    func.coalesce(User.comb_hairs, 0) >= comb_deducted,
                ).update({
                    User.scissor_hairs: func.coalesce(User.scissor_hairs, 0) - scissor_deducted,
                    User.comb_hairs: func.coalesce(User.comb_hairs, 0) - comb_deducted,
                    User.total_consumed_hairs: func.coalesce(User.total_consumed_hairs, 0) + required_hairs,
                    User.updated_at: datetime.now(),
                }, synchronize_session=False)

                if updated != 1:
                    # 并发改了卡槽分布/余额：回滚本事务（含刚插入的记录），
                    # 重查最新余额，总额不够直接报不足，够则重算扣法重试。
                    db.session.rollback()
                    fresh = User.query.get(user_id)
                    if fresh is None:
                        db.session.rollback()
                        return {'success': False, 'error': '用户不存在，扣费失败'}
                    db.session.expire(fresh)
                    available = (fresh.scissor_hairs or 0) + (fresh.comb_hairs or 0)
                    if available < required_hairs:
                        result = self._insufficient_balance_result(
                            fresh, required_hairs, available)
                        db.session.rollback()
                        print(f"CHARGE_ATOMIC_V1 并发后余额不足: user_id={user_id}, "
                              f"required={required_hairs}, available={available}")
                        return result
                    db.session.rollback()
                    print(f"CHARGE_ATOMIC_V1 卡槽分布已变重试: user_id={user_id}, "
                          f"attempt={attempt}, required={required_hairs}, "
                          f"available={available}")
                    if attempt == 3:
                        return {
                            'success': False,
                            'error': '扣费并发冲突，请重试',
                            'code': 'CHARGE_CONFLICT',
                            'required': required_hairs,
                            'available': available,
                        }
                    continue

                db.session.commit()

            except IntegrityError:
                # 并发同 task_id 抢先提交：唯一约束冲突，按已扣费返回不重复扣；
                # bundle 部分已扣（旧两步扣费遗留）则下一轮只补扣未扣部分。
                db.session.rollback()
                records = [ConsumptionRecord.query.filter_by(
                    user_id=user_id, task_id=c['task_id'],
                    service_type=c['service_type']).first() for c in charges]
                db.session.rollback()
                if all(r is not None and r.status == 'success' for r in records):
                    return self._already_consumed_result(user_id, charges, records)
                if any(r is not None and r.status == 'success' for r in records) \
                        and attempt < 3:
                    print(f"CHARGE_ATOMIC_V1 部分已扣，补扣剩余: user_id={user_id}, "
                          f"attempt={attempt}")
                    continue
                print(f"CHARGE_ATOMIC_V1 消费记录唯一冲突且无成功记录: "
                      f"user_id={user_id}, task_ids={[c['task_id'] for c in charges]}")
                return {
                    'success': False,
                    'error': '扣费记录冲突，请重试',
                    'code': 'CHARGE_CONFLICT',
                }
            except Exception as e:
                db.session.rollback()
                print(f"CHARGE_ATOMIC_V1 扣费失败已回滚: user_id={user_id}, error={e}")
                import traceback
                traceback.print_exc()
                return {'success': False, 'error': str(e)}

            # ===== commit 已成立，以下失败都不回滚扣费 =====
            remaining_scissor, remaining_comb = self._remaining_balances(user_id)

            # 推广佣金检查（仅素描/组合触发，commit 后调用一次）
            if any(c['service_type'] in ('sketch', 'combined') for c in pending):
                try:
                    from referral_service import ReferralService
                    ReferralService().check_and_grant_commission(user_id)
                except Exception as referral_error:
                    db.session.rollback()
                    print(f"CHARGE_ATOMIC_V1 推广佣金检查失败（扣费已成立不回滚）: "
                          f"user_id={user_id}, error={referral_error}")

            total_consumed = required_hairs + sum(
                r.hairs_consumed for r in existing_records)
            print(f"CHARGE_ATOMIC_V1 扣费成功: user_id={user_id}, "
                  f"services={[c['service_type'] for c in pending]}, "
                  f"task_ids={[c['task_id'] for c in pending]}, "
                  f"amount={required_hairs}, scissor={scissor_deducted}, "
                  f"comb={comb_deducted}, "
                  f"remaining_total={remaining_scissor + remaining_comb}")
            return {
                'success': True,
                'already_consumed': False,
                'task_id': charges[0]['task_id'],
                'hairs_consumed': total_consumed,
                'scissor_deducted': scissor_deducted + sum(
                    r.scissor_deducted or 0 for r in existing_records),
                'comb_deducted': comb_deducted + sum(
                    r.comb_deducted or 0 for r in existing_records),
                'remaining_scissor': remaining_scissor,
                'remaining_comb': remaining_comb,
                'remaining_total': remaining_scissor + remaining_comb,
            }

    def refund_hairs(self, user, service_type, task_id, reason='服务失败'):
        """
        退还头发丝（CHARGE_ATOMIC_V1: CAS 防重复退 + 原子加回）

        仅 status='success' 的记录可退；状态翻转与余额加回同一事务，
        并发/重复调用只有一次成功，其余返回已退过、不重复加余额。
        """
        user_id = getattr(user, 'id', None)
        if not user_id:
            return {'success': False, 'error': '用户不存在，退还失败'}
        try:
            db.session.rollback()  # 结束旧快照，按 id 重查
            consumption = ConsumptionRecord.query.filter_by(
                user_id=user_id, task_id=task_id,
                service_type=service_type).first()
            if not consumption:
                db.session.rollback()
                return {'success': False, 'error': '消费记录不存在'}
            if consumption.status != 'success':
                status = consumption.status
                db.session.rollback()
                print(f"CHARGE_ATOMIC_V1 重复退还拒绝: user_id={user_id}, "
                      f"task_id={task_id}, status={status}")
                return {'success': False, 'error': '该消费已退还或失效，不可重复退',
                        'code': 'ALREADY_REFUNDED'}

            record_id = consumption.id
            scissor_back = consumption.scissor_deducted or 0
            comb_back = consumption.comb_deducted or 0
            hairs_back = consumption.hairs_consumed or 0

            # CAS：只有把 success 翻成 failed 的那次才有资格加回余额
            flipped = ConsumptionRecord.query.filter(
                ConsumptionRecord.id == record_id,
                ConsumptionRecord.status == 'success',
            ).update({ConsumptionRecord.status: 'failed'},
                     synchronize_session=False)
            if flipped != 1:
                db.session.rollback()
                print(f"CHARGE_ATOMIC_V1 退还 CAS 冲突拒绝: user_id={user_id}, "
                      f"task_id={task_id}")
                return {'success': False, 'error': '该消费已退还或失效，不可重复退',
                        'code': 'ALREADY_REFUNDED'}

            updated = User.query.filter(User.id == user_id).update({
                User.scissor_hairs: func.coalesce(User.scissor_hairs, 0) + scissor_back,
                User.comb_hairs: func.coalesce(User.comb_hairs, 0) + comb_back,
                User.total_consumed_hairs: func.coalesce(User.total_consumed_hairs, 0) - hairs_back,
                User.updated_at: datetime.now(),
            }, synchronize_session=False)
            if updated != 1:
                db.session.rollback()
                return {'success': False, 'error': '用户不存在，退还失败'}

            db.session.commit()
            remaining_scissor, remaining_comb = self._remaining_balances(user_id)
            print(f"CHARGE_ATOMIC_V1 退还成功: user_id={user_id}, task_id={task_id}, "
                  f"refunded={hairs_back}, reason={reason}, "
                  f"remaining_total={remaining_scissor + remaining_comb}")
            return {
                'success': True,
                'refunded_hairs': hairs_back,
                'remaining_scissor': remaining_scissor,
                'remaining_comb': remaining_comb,
                'remaining_total': remaining_scissor + remaining_comb,
            }
        except Exception as e:
            db.session.rollback()
            print(f"CHARGE_ATOMIC_V1 退还失败已回滚: user_id={user_id}, "
                  f"task_id={task_id}, error={e}")
            return {'success': False, 'error': str(e)}

    def _make_history_record(self, user_id, task_id, service_type, **kwargs):
        """CHARGE_ATOMIC_V1: 只构造历史记录对象，由扣费事务统一 commit。"""
        return HistoryRecord(
            user_id=user_id,
            task_id=task_id,
            service_type=service_type,
            original_hair_url=kwargs.get('original_hair_url'),
            customer_image_url=kwargs.get('customer_image_url'),
            result_url=kwargs.get('result_url'),
            sketch_url=kwargs.get('sketch_url'),
            model_version=kwargs.get('model_version'),
            face_blend_ratio=kwargs.get('face_blend_ratio'),
            expire_at=datetime.now() + timedelta(days=45),
        )

    def get_user_balance(self, user):
        """
        获取用户余额信息
        
        Args:
            user: User 对象
        
        Returns:
            dict: 余额信息
        """
        return {
            'scissor_hairs': user.scissor_hairs,
            'comb_hairs': user.comb_hairs,
            'total_hairs': user.get_total_hairs(),
            'total_consumed': user.total_consumed_hairs,
            'total_recharge': float(user.total_recharge),
            'member_level': user.member_level,
            'is_vip': user.member_level == 'vip',
            'member_expire_at': user.member_expire_at.isoformat() if user.member_expire_at else None
        }
    
    def get_consumption_records(self, user, page=1, page_size=20):
        """
        获取用户消费记录
        
        Args:
            user: User 对象
            page: 页码
            page_size: 每页数量
        
        Returns:
            dict: {records, total, page, page_size}
        """
        query = ConsumptionRecord.query.filter_by(user_id=user.id).order_by(
            ConsumptionRecord.created_at.desc()
        )
        
        total = query.count()
        records = query.offset((page - 1) * page_size).limit(page_size).all()
        
        return {
            'records': [r.to_dict() for r in records],
            'total': total,
            'page': page,
            'page_size': page_size
        }
