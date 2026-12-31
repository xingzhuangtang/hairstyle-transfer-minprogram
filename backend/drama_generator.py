#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
短剧主角生成器（RunningHub MiniMax H3 图生视频）

应用：(10Eros-Max V3) Minimax图生视频BF16高质量加速版V3
应用 ID：2099076621587279873
节点映射（2026-12-17 tang 提供 API 示例确认）：
    图片槽位 x9：47,112,113,114,115,131,133,383,384（fieldName=image）
    时长：20（fieldName=value，默认 6 秒）
    提示词：43（fieldName=value）
    画幅：123（megapixels / aspect_ratio）
    参考图尺寸：136（ref_image_size=match）
其余节点（vae/unet/clip/steps/seed 等）不传，使用应用默认值。

注意：该应用是多图参考型，默认提示词引用图1-图9 预置人物/场景。
为避免预置人物串入，9 个图片槽位全部填客户的新发型结果图，
提示词明确以图1人物为主角。
"""

import logging
logger = logging.getLogger(__name__)

import os
import random
import json
import time
import requests

WEBAPP_ID = os.getenv("RUNNINGHUB_DRAMA_WEBAPP_ID", "2099076621587279873")

NODE_IMAGE_SLOTS = ["47", "112", "113", "114", "115", "131", "133", "383", "384"]
NODE_DURATION = "20"
NODE_PROMPT = "43"
NODE_ASPECT_RATIO = "123"

DRAMA_DURATION = 6  # 作者推荐 6 秒起步
DRAMA_MEGAPIXELS = "0.7"  # 标准档（0.4 试片 / 0.7 标准 / 0.98 高清）
DRAMA_ASPECT = "9:16"
DRAMA_MAX_RETRIES = 3  # 最大重试次数
DRAMA_RETRY_DELAY = 30  # 重试间隔（秒）

# 可重试的错误关键词
RETRYABLE_ERRORS = [
    "OutOfMemoryError",
    "显存不足",
    "VRAM",
    "服务繁忙",
    "超时",
    "timeout",
    "资源不足",
    "队列已满",
]

# ---------------------------------------------------------------------------
# DRAMA_REPO_V1 短剧剧情仓库（2026-12-30）
# 红果/番茄短剧流行题材 +「换个发型，改变命运」主线。
# 每主题 3 个场景细节 x 3 句专属台词，再与动作/镜头/氛围/结尾池随机组合，
# 单主题组合空间 3*3*10*8*8*6 = 34560 种；每次生成注入唯一随机种子，
# 同主题连点也不会是同一段剧情。精选 10 个为前端默认展示顺序（前端另行接入）。
# ---------------------------------------------------------------------------
import hashlib
import threading
import uuid

DRAMA_REPO_VERSION = "DRAMA_REPO_V1"
DRAMA_LINE_VERSION = "DRAMA_LINE_V2"  # 台词防重复轮换+逐字锁定（2026-12-30）
DRAMA_LANG_VERSION = "DRAMA_LANG_V1"  # 按界面语言普通话/英语配音，禁止日语等其他语言（2026-12-30）


def _normalize_drama_lang(lang):
    return "en" if str(lang or "").lower().startswith("en") else "zh"


def _drama_lang_lock(lang):
    if _normalize_drama_lang(lang) == "en":
        return (
            "[Language lock - highest priority] All dialogue, voiceover and narration must be in clear English only. "
            "The protagonist speaks only the specified line translated naturally into English, with lip movement matching English speech. "
            "Japanese, Korean, Chinese and every other language are strictly forbidden. "
            "Even in anime style or international scenes, speak English only. "
            "If subtitles appear, they must be English subtitles matching the spoken line."
        )
    return (
        "【语言锁定·最高优先级】全片配音必须是标准普通话中文，主角只用普通话逐字说指定台词，"
        "口型与普通话发音同步。绝对禁止日语、韩语、英语等任何其他语言的台词、配音、旁白和画外音，"
        "禁止把中文台词翻译或改说成外语；即使场景在国外、国际舞台或动漫画风，也必须说普通话。"
        "如画面出现字幕，只能是与台词一致的简体中文字幕，禁止外文字幕。"
    )

# 默认精选 10（顺序即展示顺序，不要随意调换）
DRAMA_FEATURED_KEYS = (
    "ceo", "ancient", "workplace", "city_night", "barber_legend",
    "time_travel_80s", "sweet_marriage", "system_awaken",
    "class_reunion", "red_carpet",
)

# 主题行：(key, 展示名, 分类, 命运转折梗概, 服装造型, 场景细节x3(|分隔), 专属台词x3(|分隔))
_DRAMA_THEME_ROWS = [
    # ---- 精选 10 ----
    ("ceo", "霸总办公室", "都市爽剧", "被轻视的人换上新发型走进董事会，一句话拿回属于自己的位置", "剪裁利落的高定西装/职业套装",
     "落地窗前晨光洒满长桌|电梯门开众人目光聚焦|签约桌前钢笔落下的一瞬",
     "从今天起，这里我说了算。|你们看走眼的，是我这个人。|这局，我亲自来收。"),
    ("ancient", "古装江湖", "古装武侠", "落魄侠客束起新发重出江湖，一剑震住满堂", "飘逸古装长袍，衣袂带风",
     "竹林深处雾气弥漫|客栈门口风铃骤响|城楼之上晚霞如血",
     "江湖路远，我回来了。|这一剑，为故人而出。|从今往后，无人敢欺我。"),
    ("workplace", "职场逆袭", "都市爽剧", "被排挤的职场人换发型后气场全开，方案惊艳全场", "干练职业装，气场全开",
     "会议室投影亮起的瞬间|工位前同事窃窃私语|落地窗边逆光回眸",
     "这个方案，我来定。|低估我，是你们最大的失误。|升职加薪，靠的是实力。"),
    ("city_night", "都市夜景", "都市情感", "霓虹夜街里换了发型的他/她，与命运撞个满怀", "时尚都市穿搭，霓虹映衬",
     "雨后街道霓虹倒影|天桥上车流如河|便利店门口暖光洒落",
     "这座城市，今晚为我亮灯。|换个发型，换种人生。|好久不见，我已经不一样了。"),
    ("barber_legend", "理发师传奇", "行业逆袭", "小店理发师一剪成名，剪出贵人的命运也剪出自己的传奇", "干净利落的理发师围裙与衬衫",
     "老街理发店镜前灯亮起|剪刀在指尖翻飞特写|店门口排起长队",
     "我剪的不是头发，是人生。|一剪下去，命运就变了。|这把剪刀，跟了我半辈子。"),
    ("time_travel_80s", "重生八零", "年代重生", "重生回到八十年代，换个发型从摆摊开始改写一生", "八十年代复古衬衫与喇叭裤/碎花裙",
     "供销社门口人头攒动|老式自行车铃声清脆|夜市摊位灯泡亮起",
     "这一世，我要活出个样来。|八零年代，遍地是机会。|命运，我自己改。"),
    ("sweet_marriage", "先婚后爱", "甜宠爱情", "闪婚后换了发型的他/她，让冷面伴侣第一次心动", "温柔居家或精致约会装",
     "清晨厨房阳光洒落|民政局门口红本在手|雨天同一把伞下",
     "余生请多指教，这次是认真的。|你换了发型，我心动了。|先婚后爱，爱的是你。"),
    ("system_awaken", "系统觉醒", "系统爽剧", "换发型那一刻系统觉醒，人生从此开挂", "简约现代装，眼神锐利",
     "镜前光幕凭空浮现|闹钟响起时间仿佛静止|街头人潮中光芒锁定主角",
     "系统绑定成功，人生重启。|从今天起，我开挂了。|任务来了，奖励我全要。"),
    ("class_reunion", "同学聚会", "打脸爽剧", "同学聚会上被嘲笑的他/她换发型惊艳登场，身份反转", "低调奢华的聚会装扮",
     "酒店包间门被推开|老同学举杯的手停在半空|停车场豪车灯光亮起",
     "好久不见，我还是我，只是你们不认识了。|当年看不起我的人，今天都到了。|这杯酒，敬我们各自的人生。"),
    ("red_carpet", "红毯封神", "星光舞台", "无名小卒换发型走上红毯，闪光灯下封神", "华丽礼服/高定西装，星光熠熠",
     "红毯尽头闪光灯如昼|签名墙前转身定格|台阶上裙摆/衣角扬起",
     "这条红毯，我等了十年。|今晚的星光，属于我。|从无名到封神，只差一个发型。"),
    # ---- 国际舞台 ----
    ("global_stage", "走出国门", "国际舞台", "中国青年换上新发型走出国门，在国际舞台上让世界看见中国面孔", "融合东方元素的国际时尚造型",
     "国际机场出发大厅国旗飘扬|世界舞台聚光灯下|异国街头东方元素惊艳路人",
     "我代表中国，站上这个舞台。|走出国门，让世界认识我。|东方之美，今晚闪耀世界。"),
    ("paris_fashion", "巴黎时装周", "国际舞台", "中国设计师/模特换发型亮相巴黎时装周，东方美学征服秀场", "东方刺绣元素高定造型",
     "巴黎秀场T台灯光亮起|埃菲尔铁塔下回眸|秀场后台镜前深呼吸",
     "东方美学，今晚走进巴黎。|这场秀，我要让世界记住中国。|时尚无国界，美有故乡。"),
    ("hollywood_star", "好莱坞试镜", "国际舞台", "无名演员换发型走进好莱坞试镜间，一段表演震住选角导演", "简约试镜装，眼神有戏",
     "试镜间门推开光线涌入|聚光灯下独白特写|走廊里深呼吸整理发型",
     "这个角色，非我莫属。|给我三分钟，我演给你看。|梦想再远，也要走出国门。"),
    ("diplomat", "外交风采", "国际舞台", "年轻外交官换上利落发型，在国际会议上为中国发声", "庄重得体的外交礼服/西装",
     "国际会议厅各国旗帜林立|发言席前话筒亮起|会场外台阶上迎风而立",
     "中国立场，我来阐明。|大国风范，从容自信。|这一次，让世界听见我们的声音。"),
    ("travel_world", "环球旅行家", "国际舞台", "换个发型背起行囊环游世界，在异国街头遇见新的人生", "旅行风穿搭，背包与相机",
     "异国古城石板路晨光|海边悬崖迎风张开双臂|火车窗外风景飞驰",
     "世界那么大，我换个发型去看看。|下一站，是我的人生。|走遍世界，才懂家乡的美。"),
    # ---- 逆袭打脸 ----
    ("hidden_heir", "隐藏继承人", "身份反转", "被当成普通人的他/她换发型后亮明身份，竟是豪门继承人", "低调转奢华的继承人造型",
     "家族祠堂大门开启|董事会全员起立|豪车车队停在身后",
     "我隐藏了十年，今天不装了。|这个家，该我来当了。|继承人的位置，我坐定了。"),
    ("fake_heiress_swap", "真假千金", "身份反转", "被抱错的人生换发型后真相大白，真千金/真少爷强势归来", "精致千金/少爷造型，气场逼人",
     "豪宅楼梯上缓缓走下|亲子鉴定报告揭晓一刻|晚宴全场目光聚焦",
     "属于我的，我要全部拿回来。|假的终究是假的，我回来了。|这一次，没人能把我赶走。"),
    ("divorce_rebirth", "离婚逆袭", "女性成长", "离婚后换发型重生，事业爱情双丰收让前任高攀不起", "独立自信的都市精英装",
     "民政局门口摘下戒指|新办公室落地窗前|健身房汗水与笑容",
     "离婚不是结束，是我的开始。|谢谢你放手，我才能发光。|现在的我，你高攀不起。"),
    ("comeback_star", "过气明星翻红", "星光舞台", "过气明星换发型参加综艺，一夜翻红重回巅峰", "舞台造型，星光不减当年",
     "综艺舞台灯光骤亮|后台镜前整理新发型|粉丝应援灯海亮起",
     "我还没过气，我只是换了个发型。|巅峰，我回来了。|这一次，我要红得更久。"),
    ("village_to_city", "小镇青年进城", "励志逆袭", "小镇青年换发型闯荡大城市，从出租屋走到写字楼顶层", "从朴素到干练的进城青年装",
     "火车站出站口人潮涌动|出租屋小窗望向霓虹|写字楼顶层俯瞰城市",
     "小镇青年，也能闯出一片天。|大城市，我来了。|我的命运，不在小镇的井里。"),
    ("street_vendor_king", "夜市摊王", "市井逆袭", "夜市摊主换发型后摊位爆红，从路边摊做到连锁品牌", "干净利落的摊主围裙装",
     "夜市烟火气升腾|摊位前排起长龙|收摊后数着一天的收获微笑",
     "路边摊，也能做出大品牌。|烟火气里，藏着我的人生。|这一摊，我要做到全国。"),
    ("delivery_hero", "骑手逆袭", "市井逆袭", "外卖骑手换发型后被伯乐相中，跑出自己的人生赛道", "骑手制服转干练便装",
     "城市街道疾驰的身影|送餐后擦汗抬头微笑|颁奖台上举起奖杯",
     "每一单，都是我人生的台阶。|跑得快，更要跑得远。|平凡岗位，也能跑出传奇。"),
    ("security_guard", "隐藏高手保安", "都市爽剧", "小区保安换发型后显露真功夫，危急时刻一招制敌", "保安制服下藏不住的高手气场",
     "小区门口夜色深沉|监控室屏幕闪烁|危急时刻挺身而出",
     "我只是个保安，但别惹我。|守护这里，是我的职责。|高手在民间，说的就是我。"),
    ("ordinary_hero", "平凡英雄", "市井逆袭", "普通人换发型后勇敢站出来，成为街坊心中的英雄", "朴素日常装，眼神坚定",
     "老街巷口晨光|邻里围拢竖起大拇指|雨夜伸出援手的一刻",
     "我只是做了该做的事。|平凡的人，也能发光。|这条街，我来守护。"),
    ("rebirth_revenge", "重生复仇", "重生爽剧", "重生归来换发型布局复仇，让仇人一一付出代价", "冷峻复仇者造型，眼神如刀",
     "雨夜墓园撑伞而立|棋盘前落下关键一子|仇人面前微笑登场",
     "上一世的债，这一世来还。|我回来了，你们准备好了吗。|复仇的棋局，现在开始。"),
    ("lucky_star", "锦鲤体质", "轻松喜剧", "换发型后锦鲤附体，好运连连挡都挡不住", "明亮幸运色穿搭，笑容灿烂",
     "刮刮乐揭晓瞬间|抽奖转盘停在特等奖|雨后彩虹下张开双臂",
     "换个发型，好运全来了。|锦鲤本鲤，就是我。|运气也是实力的一部分。"),
    # ---- 古装玄幻 ----
    ("palace_intrigue", "宫斗上位", "古装宫斗", "冷宫之人换发型重获圣宠，一步步登上后位/权臣之位", "华贵宫装，步摇轻晃",
     "深宫长廊灯火摇曳|御花园中回眸一笑|大殿之上众臣俯首",
     "这深宫，我要活到最后。|圣宠，是我自己挣来的。|从冷宫到凤座，只差一步。"),
    ("emperor_return", "帝王归来", "古装爽剧", "落难帝王换发型重整山河，君临天下", "帝王龙袍/凤袍，威严天成",
     "金銮殿龙椅前转身|城楼上俯瞰万里江山|战旗猎猎迎风招展",
     "朕的江山，朕自己夺回来。|君临天下，万民归心。|这天下，终究是我的。"),
    ("cultivation", "仙侠问道", "仙侠玄幻", "凡人换发型踏入仙途，一剑飞升问道长生", "仙气飘飘的修仙道袍",
     "云海之巅御剑而立|宗门大殿钟声悠扬|雷劫之下衣袂翻飞",
     "仙路漫漫，我自一剑破之。|凡人也可逆天改命。|问道长生，始于今日。"),
    ("martial_master", "武道宗师", "武侠爽剧", "武馆学徒换发型悟道，一战成名成宗师", "练功服转宗师长袍",
     "武馆擂台锣声响起|瀑布下练拳水花四溅|山门前众弟子行礼",
     "武道之路，唯勤不破。|这一拳，是我十年的功夫。|宗师之名，我当得起。"),
    ("doctor_genius", "神医下山", "都市爽剧", "神医换发型下山行医，一针救人震惊全场", "白大褂或中式长衫，银针在手",
     "医院走廊急促脚步|银针落下特写|患者家属喜极而泣的画外声",
     "有我在，人就死不了。|这一针，救的是命。|神医下山，只为救人。"),
    ("metaphysics_master", "玄学大师", "玄学爽剧", "玄学大师换发型开馆，一卦定乾坤", "中式盘扣上衣，罗盘在手",
     "老街玄学馆门帘掀起|罗盘指针转动特写|烛光下掐指一算",
     "天机不可泄，但我能改。|这一卦，定你一生。|命运在我手里，不在天上。"),
    ("republican_era", "民国风云", "年代传奇", "民国乱世换发型登场，商界/梨园风云人物", "民国长衫/旗袍，风华绝代",
     "老上海滩霓虹招牌|梨园舞台水袖翻飞|黄包车穿过石板路",
     "乱世之中，我自有我的活法。|这上海滩，有我一席之地。|风华绝代，说的就是我。"),
    ("war_hero", "军旅荣光", "热血军旅", "新兵换上利落发型苦练成兵王，荣誉加身", "笔挺军装，身姿如松",
     "训练场尘土飞扬|授勋仪式红旗招展|哨位上迎着朝阳敬礼",
     "穿上这身军装，就不能认输。|兵王之名，是练出来的。|保家卫国，无上荣光。"),
    # ---- 行业精英 ----
    ("barber_competition", "理发大赛冠军", "行业逆袭", "无名理发师换发型参赛，一剪夺冠震惊业界", "专业理发师竞赛造型",
     "大赛舞台聚光灯下|剪刀与推子特写交错|奖杯举起彩带飘落",
     "冠军的剪刀，只认实力。|这一剪，我练了十年。|理发师也能站上最高领奖台。"),
    ("hair_salon_empire", "美发帝国", "行业逆袭", "从一家小店到连锁美发帝国，换发型开启商业传奇", "企业家西装，意气风发",
     "第一家小店开业剪彩|连锁门店招牌依次亮起|总部大楼前仰望",
     "从一把剪刀，到一个帝国。|美发行业，我来重新定义。|我的店，要开遍全国。"),
    ("image_consultant", "形象改造师", "行业逆袭", "形象改造师换发型后点石成金，让每个客户改头换面", "时尚顾问造型，品味出众",
     "改造工作室镜墙林立|客户揭晓新形象的惊呼画外|时尚杂志拍摄现场",
     "没有丑人，只有没找到发型的人。|我改造的，是自信。|换个发型，人生就换了。"),
    ("fashion_designer", "时尚设计师", "行业精英", "设计师换发型发布新作，秀场惊艳全场", "设计师先锋造型",
     "秀场后台模特整装画外|设计图稿铺满桌面|谢幕时掌声雷动",
     "我的设计，为东方而生。|时尚是态度，我的态度是自信。|这一季，我说了算。"),
    ("chef_master", "厨神争霸", "行业精英", "小厨师换发型参加厨神大赛，一道菜征服评委", "洁白厨师服，厨师帽挺立",
     "灶台火焰升腾|摆盘特写如艺术品|评委尝第一口的惊叹画外",
     "好菜，是用心做的。|厨神之名，我来拿。|人间烟火气，最抚凡人心。"),
    ("lawyer_elite", "律政精英", "行业精英", "律师换发型走进法庭，一番辩护扭转乾坤", "律政精英西装，目光如炬",
     "法庭大门推开|辩护席上慷慨陈词|走出法院阳光洒落",
     "正义也许会迟到，但我不会。|这个案子，我接了。|法庭之上，实力说话。"),
    ("detective_mystery", "悬疑探案", "悬疑推理", "侦探换发型接手奇案，抽丝剥茧真相大白", "侦探风衣，目光敏锐",
     "雨夜案发现场警戒线|证据墙前红线交错|真相揭晓时推了推眼镜",
     "真相只有一个，我找到了。|凶手，就在我们中间。|这个案子，没那么简单。"),
    ("startup_founder", "创业融资", "商战传奇", "创业者换发型路演融资，一句话打动投资人", "创业者简约干练装",
     "路演舞台大屏幕亮起|深夜办公室灯火通明|签约握手闪光灯亮起",
     "我的梦想，值得投资。|创业维艰，但我不退。|下一个独角兽，就是我们。"),
    ("investor_legend", "投资大佬", "商战传奇", "投资人换发型后眼光毒辣，一笔投资封神", "低调奢华的投资人造型",
     "交易所大屏数字跳动|高尔夫球场挥杆|财经杂志封面拍摄",
     "眼光，是我最贵的资产。|风口之上，我先到。|投资投的是人，我看人很准。"),
    ("scientist", "科学家突破", "行业精英", "科学家换发型攻克难题，成果震惊学界", "白大褂，眼神专注",
     "实验室仪器灯光闪烁|公式写满整面白板|发布会掌声雷动",
     "真理，值得我一生追寻。|这个难题，今天破了。|科学之光，照亮未来。"),
    ("astronaut", "航天梦想", "热血梦想", "航天员换上利落发型出征太空，星辰大海", "航天服，头盔在手",
     "发射塔下仰望火箭|训练舱内专注操作|舷窗外地球蔚蓝",
     "星辰大海，是我的征途。|中国航天，永远向前。|这一飞，为祖国而飞。"),
    ("teacher_mentor", "乡村教师", "温情励志", "乡村教师换发型坚守大山，桃李满天下", "朴素教师装，笑容温暖",
     "大山深处小学升旗|黑板上粉笔字特写|学生们送花画外欢笑",
     "大山里的孩子，也配有梦想。|我守的不是山，是希望。|桃李满天下，此生无憾。"),
    ("firefighter", "消防英雄", "热血职业", "消防员换上利落发型逆火而行，守护万家灯火", "消防制服，坚毅勇敢",
     "警铃响起疾跑出警|火场逆行背影|归队时夕阳洒落",
     "逆火而行，是我的职责。|万家灯火，我来守护。|只要还有人没出来，我就不退。"),
    ("police_officer", "警察荣光", "热血职业", "警察换上利落发型破获大案，警徽闪耀", "笔挺警服，警徽闪光",
     "警局大厅步伐铿锵|雨夜追捕街巷|授奖台上敬礼",
     "警徽之下，无愧于心。|案子不破，我不休息。|守护这座城，是我的使命。"),
    ("pilot_captain", "机长风采", "行业精英", "机长换上利落发型驾驶航班，蓝天之上从容自信", "机长制服，肩章闪亮",
     "驾驶舱仪表灯光|舷梯上迎风走下|云海之上阳光万里",
     "蓝天之上，我来掌舵。|每一次起降，都是承诺。|机长广播：我们平安抵达。"),
    ("craftsman", "大国工匠", "行业精英", "工匠换发型精益求精，一双手造出国之重器", "工匠工装，手上老茧是勋章",
     "车间机床火花四溅|精密零件特写|大国重器揭幕时刻",
     "工匠精神，就是把一件事做到极致。|我这双手，造的是国之重器。|慢工出细活，匠心铸国魂。"),
    ("rural_riches", "乡村致富", "乡村振兴", "返乡青年换发型带乡亲致富，绿水青山变金山银山", "新农人清爽穿搭",
     "梯田晨光层层叠叠|直播带货田间地头|丰收时节谷仓满溢",
     "绿水青山，就是金山银山。|我回乡，是要带大家一起富。|这片土地，养育了我，我来回报它。"),
    # ---- 情感青春 ----
    ("campus_youth", "青春校园", "青春校园", "学生换发型后惊艳校园，青春从此闪闪发光", "清爽校服/校园穿搭",
     "操场跑道阳光洒落|教室窗边微风拂发|毕业季抛起学士帽",
     "青春不留遗憾，从发型开始。|这个夏天，我闪闪发光。|毕业不是结束，是开始。"),
    ("first_love", "初恋重逢", "都市情感", "多年后换发型重逢初恋，心动如初", "温柔得体的重逢装扮",
     "老街咖啡馆窗边|雨天屋檐下对视|夕阳下并肩而行",
     "好久不见，你还是我心动的样子。|兜兜转转，还是你。|这次，我不想再错过。"),
    ("childhood_sweetheart", "青梅竹马", "甜宠爱情", "青梅竹马换发型后表白，从小到大的喜欢藏不住了", "邻家清新穿搭",
     "老巷子口梧桐树下|儿时照片墙前|摩天轮升到最高点",
     "从小到大，我只喜欢你。|青梅竹马，也能白头到老。|这句话，我憋了二十年。"),
    ("contract_lover", "契约恋人", "甜宠爱情", "契约恋人换发型假戏真做，心动不受控制", "精致约会造型",
     "高级餐厅烛光晚餐|契约文件签下瞬间|雨夜追出来表白",
     "契约是假的，心动是真的。|假戏真做，我认了。|这份契约，我想续一辈子。"),
    ("wedding_day", "婚礼当天", "情感反转", "婚礼当天换发型惊艳全场，嫁给爱情也嫁给自己", "婚纱/礼服，幸福洋溢",
     "婚礼大门缓缓开启|花瓣雨中缓缓走来|交换戒指特写",
     "今天，我嫁给爱情，也嫁给自己。|最美的发型，配最对的人。|余生，请多指教。"),
    ("family_drama", "家长里短", "家庭温情", "换发型后在家庭里找回自己，婆媳/亲子关系破冰", "温馨居家装",
     "年夜饭桌热气腾腾|老照片前感慨|阳台上晒太阳微笑",
     "一家人，和和气气最重要。|我先爱自己，才能爱这个家。|日子是过出来的，不是吵出来的。"),
    ("silver_hair_elegance", "银发优雅", "温情励志", "银发长者换发型后优雅绽放，年龄只是数字", "优雅得体的银发造型",
     "公园晨练太极身影|旗袍/中山装风采|孙辈簇拥欢笑画外",
     "年龄只是数字，优雅是一辈子。|银发也可以很时尚。|活到老，美到老。"),
    ("pet_companion", "萌宠治愈", "温情治愈", "换发型后与萌宠相遇，生活被治愈", "休闲治愈系穿搭",
     "公园草地与萌宠奔跑|窗边阳光下依偎|雨天抱着萌宠看雨",
     "生活再难，有它就甜。|它治愈我，我陪伴它。|换个发型，换种心情。"),
    # ---- 舞台竞技 ----
    ("singer_stage", "歌手舞台", "星光舞台", "歌手换发型登台献唱，一开口惊艳全场", "舞台演出服，话筒在手",
     "舞台追光打下|高音飙起特写|观众席灯海摇曳",
     "这首歌，唱给不放弃的自己。|舞台，是我的人生。|一开口，就要惊艳全场。"),
    ("dancer_spotlight", "舞者高光", "星光舞台", "舞者换发型登台，一支舞跳出人生", "舞者练功服转演出服",
     "练功房镜墙前压腿|舞台水袖/裙摆飞扬|谢幕时汗水与笑容",
     "舞蹈，是我无声的语言。|台上一分钟，台下十年功。|这一舞，为梦想而跳。"),
    ("model_runway", "超模T台", "星光舞台", "模特换发型走上T台，气场碾压全场", "超模高定造型，长腿气场",
     "T台尽头定点回眸|后台化妆镜前|闪光灯连成一片",
     "T台之上，我就是女王/王者。|气场，是走出来的。|每一步，都算数。"),
    ("idol_debut", "偶像出道", "星光舞台", "练习生换发型出道舞台，一夜爆红", "偶像舞台造型，闪闪发光",
     "出道舞台灯光炸裂|练习室深夜汗水|粉丝应援牌海洋",
     "出道这一天，我等了三年。|舞台中央，是我的位置。|梦想成真，就在今晚。"),
    ("sports_champion", "体育冠军", "热血竞技", "运动员换发型夺冠，站上最高领奖台", "国家队队服，奖牌闪耀",
     "冲线瞬间振臂高呼|领奖台国旗升起|训练场晨光中奔跑",
     "冠军，是拼出来的。|国旗升起时，一切都值了。|我的对手，只有昨天的自己。"),
    ("boxing_champion", "拳王归来", "热血竞技", "拳手换发型重返擂台，一拳夺回金腰带", "拳手战袍，目光如炬",
     "擂台灯光打下|出拳特写汗水飞溅|金腰带高高举起",
     "倒下不可怕，站不起来才可怕。|金腰带，我拿回来了。|拳台之上，只认实力。"),
    ("esports_king", "电竞封神", "热血竞技", "电竞选手换发型夺冠，捧起世界冠军奖杯", "战队队服，耳机在手",
     "比赛舞台大屏亮起|决胜局操作特写|捧杯瞬间彩带飘落",
     "冠军奖杯，我们拿下了。|电竞也是体育，也为国争光。|这一战，封神。"),
    ("racing_driver", "赛车手", "热血竞技", "赛车手换发型冲线夺冠，速度与激情", "赛车服，头盔在手",
     "赛道弯道漂移|冲线旗挥舞瞬间|香槟喷洒庆祝",
     "速度，是我的信仰。|冲线那一刻，世界安静了。|赛道之上，只争第一。"),
    ("livestream_star", "直播爆红", "网红经济", "主播换发型开播，一夜涨粉百万", "主播精致造型，补光灯前",
     "直播间灯光亮起|弹幕刷屏特写|下播后看着数据微笑",
     "家人们，今晚我们破纪录。|直播间里，也有大梦想。|涨粉百万，感谢每一个你。"),
    ("short_video_creator", "短剧演员", "网红经济", "短剧演员换发型爆红，演什么火什么", "多变造型，眼神有戏",
     "拍摄现场打板瞬间|一秒入戏特写|播放量破亿的屏幕",
     "短剧虽短，梦想很长。|演什么，就要像什么。|下一部，我还要爆。"),
    ("writer_hit", "网文作家", "行业精英", "网文作家换发型新书爆款，版权卖出天价", "作家文艺穿搭",
     "深夜键盘敲击特写|新书发布会现场|影视改编签约仪式",
     "我写的故事，要拍成剧了。|文字，是我的江湖。|爆款，是熬出来的。"),
    ("painter_genius", "画家成名", "艺术人生", "画家换发型办展，一幅画拍出天价", "艺术家随性造型",
     "画室颜料斑斓|画展现场观众驻足|拍卖槌落下瞬间",
     "我画的是人生，不只是风景。|艺术，终会发光。|这一笔，值千金。"),
    # ---- 冒险科幻 ----
    ("sci_fi_future", "未来科幻", "科幻冒险", "未来世界换发型觉醒，驾驶机甲守护地球", "未来感科技造型",
     "未来都市飞行器穿梭|机甲驾驶舱启动|星球表面迎风而立",
     "未来已来，我来守护。|机甲启动，目标星辰。|人类的命运，由我们自己决定。"),
    ("cyberpunk", "赛博都市", "科幻冒险", "赛博都市换发型成为传奇黑客/赏金猎人", "赛博朋克霓虹造型",
     "霓虹雨巷全息广告|数据流在眼前奔涌|高楼天台俯瞰都市",
     "在这个都市，我就是传奇。|代码之下，自由无价。|霓虹再亮，也盖不住我的光。"),
    ("apocalypse_survivor", "末世求生", "末世冒险", "末世中换发型成为领袖，带领众人寻找希望", "末世生存者装扮",
     "废墟之上眺望远方|篝火旁众人围坐画外|黎明第一缕光洒落",
     "末世之中，希望不灭。|跟我走，我带你们活下去。|活着，就是胜利。"),
    ("island_adventure", "荒岛求生", "冒险求生", "荒岛求生换发型自力更生，绝境逢生", "求生者简装，目光坚毅",
     "海滩篝火升起|椰子树下搭建庇护所|救援船出现在海平线",
     "绝境之中，我从不放弃。|荒岛之上，我活成了传奇。|希望，总在海平线那头。"),
    ("treasure_hunt", "寻宝冒险", "冒险求生", "寻宝者换发型深入秘境，揭开宝藏之谜", "探险者装扮，地图在手",
     "古墓石门缓缓开启|火把照亮壁画|宝藏光芒映亮脸庞",
     "宝藏就在前方，跟我来。|千年的秘密，今天揭晓。|冒险，是我的本能。"),
    ("spy_mission", "特工任务", "动作悬疑", "特工换发型潜入敌营，完成不可能的任务", "特工黑西装/晚礼服，冷峻干练",
     "晚宴人群中穿梭|激光走廊屏息通过|天台直升机接应",
     "任务完成，撤退。|我的身份，是秘密。|不可能的任务，我来完成。"),
]

# 随机组合池：动作/镜头/氛围/结尾与主题场景、台词交叉组合
_DRAMA_ACTIONS = (
    "推门而入，停步回眸看向镜头",
    "抬手整理衣领/衣襟，缓缓抬头，眼神坚定",
    "从镜面倒影中走出，走向现实中的光",
    "迎着光大步走来，在镜头前稳稳停住",
    "轻轻拨开额前发丝，自信微笑",
    "转身衣角扬起，回头一瞥气场全开",
    "登上台阶/高处，俯瞰全场后看向镜头",
    "伸手接过属于自己的象征物，握紧抬头",
    "在风中站定，发丝轻扬，目光望向远方再转回镜头",
    "低头深呼吸，再抬头时眼里全是光",
)
_DRAMA_CAMERAS = (
    "低角度缓慢推近，最后定格面部特写",
    "环绕主角半圈，从侧面转到正面特写",
    "先拍镜面/玻璃倒影，再无缝转到真人实景",
    "慢动作跟拍主角行走，最后快速推镜定格",
    "从发梢特写缓缓拉开到全身，再推回面部",
    "逆光剪影开场，光线转亮露出面部特写",
    "快速推镜到眼神特写，结尾微微拉开",
    "高角度缓缓下降环绕，最后停在正面中景",
)
_DRAMA_DETAILS = (
    "晨光中尘埃浮动，画面通透",
    "霓虹/灯光在地面形成倒影",
    "微风吹动衣角和发梢",
    "闪光灯/光点在背景轻轻闪烁",
    "雨后水光或雾气营造氛围",
    "金色逆光勾勒人物轮廓",
    "花瓣/纸屑/光斑缓缓飘落（与场景适配时）",
    "背景人群虚化成光影，只突出主角",
)
_DRAMA_ENDINGS = (
    "结尾大门/光幕开启，强光涌入，主角迎光定格",
    "结尾画外掌声/欢呼渐起，主角微笑点头定格",
    "结尾象征物/灯光亮起，主角眼神特写定格",
    "结尾众人目光（虚化背影）齐聚主角，主角从容定格",
    "结尾音乐推向高潮，主角转身回眸定格",
    "结尾镜头缓缓拉远，主角立于场景中央如海报定格",
)
_DRAMA_SOUNDS = {
    "古装": "风声、衣袂声与古琴/弦乐背景音乐",
    "仙侠": "风声、剑鸣与空灵弦乐背景音乐",
    "武侠": "风声、衣袂声与鼓点弦乐背景音乐",
    "年代": "市井人声、自行车铃等年代环境音与怀旧音乐",
    "甜宠": "轻柔钢琴与环境音，温暖治愈",
    "青春": "校园环境音与清新吉他音乐",
    "星光": "闪光灯声、掌声与高燃舞台音乐",
    "国际": "掌声、快门声与恢弘弦乐背景音乐",
    "热血": "鼓点渐强与环境音，燃向高潮",
    "科幻": "电子音效与未来感合成音乐",
    "悬疑": "低沉弦乐与环境静默营造紧张感",
}
_DRAMA_SOUND_DEFAULT = "环境音效与电影感背景音乐渐强"


def _drama_sound(category):
    for kw, sound in _DRAMA_SOUNDS.items():
        if kw in category:
            return sound
    return _DRAMA_SOUND_DEFAULT


def _build_theme(row):
    key, name, category, premise, outfit, scenes, lines = row
    return {
        "key": key, "name": name, "category": category,
        "premise": premise, "outfit": outfit,
        "scenes": tuple(scenes.split("|")),
        "lines": tuple(lines.split("|")),
        "featured": key in DRAMA_FEATURED_KEYS,
    }


DRAMA_THEMES = {row[0]: _build_theme(row) for row in _DRAMA_THEME_ROWS}

# 仓库自检：坏数据在导入时就大声失败，不静默降级
assert len(DRAMA_THEMES) == len(_DRAMA_THEME_ROWS) >= 60, "DRAMA_REPO_V1 主题数不足或 key 重复"
assert all(k in DRAMA_THEMES for k in DRAMA_FEATURED_KEYS), "DRAMA_REPO_V1 精选 key 缺失"
assert all(len(t["scenes"]) >= 3 and len(t["lines"]) >= 3 for t in DRAMA_THEMES.values())


def _base_prompt(theme, lang="zh"):
    return (
        f"图1人物是唯一主角，全程严格保持图1人物的脸和新发型完全一致、不变形、不换发型。"
        f"6秒竖屏短剧《{theme['name']}》（{theme['category']}）：{theme['premise']}。"
        f"主角造型：{theme['outfit']}。核心主线是「换个发型，改变命运」："
        f"开场主角已是图1的新发型，用镜面、光影和众人反应表现改头换面的命运转折，不要出现旧发型。"
        f"剧情完整有起承转合和爽感/记忆点。全片只有主角说一句指定台词（见下方【唯一台词】），必须逐字说出、口型同步，不得改词、不得加词、不得说其他话。"
        f"{_drama_lang_lock(lang)}"
        f"{_drama_sound(theme['category'])}，电影感光影。"
        f"不要出现其他清晰的主要人物（他人只能是虚化背影），不要文字、不要水印；如有字幕只能简体中文。"
    )


# 兼容旧接口：app.py 用 DRAMA_TEMPLATES 校验 template 并取 name
DRAMA_TEMPLATES = {
    key: {
        "name": theme["name"],
        "category": theme["category"],
        "featured": theme["featured"],
        "prompt": _base_prompt(theme),
    }
    for key, theme in DRAMA_THEMES.items()
}


def list_drama_themes(featured_only=False):
    """剧情仓库清单：精选在前（按 DRAMA_FEATURED_KEYS 顺序），其余按仓库顺序。"""
    ordered = [DRAMA_THEMES[k] for k in DRAMA_FEATURED_KEYS]
    ordered += [t for k, t in DRAMA_THEMES.items() if k not in DRAMA_FEATURED_KEYS]
    return [
        {"key": t["key"], "name": t["name"], "category": t["category"], "featured": t["featured"]}
        for t in ordered if not featured_only or t["featured"]
    ]


def _new_seed(seed=None):
    """唯一随机种子：默认每次生成都不同；传入 seed 可复现同一变体（调试用）。"""
    if seed is not None:
        return int(seed) & 0x7FFFFFFF
    return uuid.uuid4().int & 0x7FFFFFFF


def _rng_for(tag, seed):
    digest = hashlib.sha256(f"{DRAMA_REPO_VERSION}:{tag}:{seed}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))

# DRAMA_LINE_V2：台词防重复轮换。
# 原逻辑每主题仅 3 句且每次独立随机，连抽同一句概率 1/3，实测环境变了台词却一样。
# 现改为洗牌袋轮换：同一主题/风格的 3 句核心台词轮完一轮才重复，
# 且跨轮第一句不与上一轮最后一句相同，保证连续两次核心台词必不同。
# 状态落盘 drama_line_state.json，后端重启后也不与重启前最后一句撞车。
# 核心台词再叠加随机短尾句（8 种），单主题完整台词 3x8=24 种。
_DRAMA_LINE_TAILS = (
    "这一次，不回头。", "就从现在开始。", "命运，由我改写。", "记住这一刻。",
    "我的人生，我做主。", "新的开始，来了。", "这一刻，属于我。", "向前走，不停步。",
)
_SKETCH_LINE_TAILS = (
    "故事继续。", "光在前方。", "不回头。", "就从这一刻。",
    "梦在继续。", "向前走。", "心中有光。", "新的篇章来了。",
)
_LINE_STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drama_line_state.json")
_LINE_STATE_LOCK = threading.Lock()
_LINE_STATE_MEM = {}


def _load_line_state():
    try:
        with open(_LINE_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return dict(_LINE_STATE_MEM)


def _save_line_state(state):
    _LINE_STATE_MEM.clear()
    _LINE_STATE_MEM.update(state)
    try:
        tmp = _LINE_STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, _LINE_STATE_PATH)
    except Exception as e:  # 落盘失败不阻断生成，内存轮换仍生效
        logger.warning("%s line_state save failed: %s", DRAMA_LINE_VERSION, e)


def _pick_line(tag, lines, tails, rng, explicit_seed=False):
    """返回 (line_i, tail_i, full_line)。explicit_seed 调试复现时走确定性随机；
    生产路径（seed=None）走洗牌袋，保证与上一次同 tag 核心台词不同。"""
    tail_i = rng.randrange(len(tails))
    if explicit_seed or len(lines) <= 1:
        line_i = rng.randrange(len(lines))
    else:
        with _LINE_STATE_LOCK:
            state = _load_line_state()
            entry = state.get(tag) or {}
            bag = [i for i in entry.get("bag", []) if isinstance(i, int) and 0 <= i < len(lines)]
            last = entry.get("last")
            if not bag:
                bag = list(range(len(lines)))
                rng.shuffle(bag)
                if bag[0] == last and len(bag) > 1:
                    bag[0], bag[1] = bag[1], bag[0]
            line_i = bag.pop(0)
            state[tag] = {"bag": bag, "last": line_i}
            _save_line_state(state)
    return line_i, tail_i, lines[line_i] + tails[tail_i]


def _line_lock_text(line, lang="zh"):
    if _normalize_drama_lang(lang) == "en":
        return (
            f"[Only line - locked] The protagonist says only this line, translated naturally into English: \"{line}\" "
            "Speak the English translation clearly and completely. Do not speak the Chinese original, "
            "do not add or change the meaning, and do not say any other words. "
            + _drama_lang_lock(lang)
        )
    return (
        f"【唯一台词·逐字锁定】主角全片只用标准普通话说这一句：「{line}」"
        "必须逐字、完整、清晰说出，禁止改写、禁止同义替换、禁止省略、"
        "禁止说任何其他台词，画外音也不得说别的词。"
        + _drama_lang_lock(lang)
    )


def build_drama_prompt(template_key, seed=None, lang="zh"):
    """按主题随机组装一次剧情变体。未知主题直接抛错，不静默降级到默认主题。

    返回 dict：prompt / theme_key / theme_name / variant_id / seed
    """
    theme = DRAMA_THEMES.get(template_key)
    if theme is None:
        raise ValueError(f"未知短剧主题: {template_key!r}（DRAMA_REPO_V1 共 {len(DRAMA_THEMES)} 个主题）")
    explicit_seed = seed is not None
    seed = _new_seed(seed)
    rng = _rng_for(template_key, seed)
    scene_i = rng.randrange(len(theme["scenes"]))
    line_i, tail_i, line = _pick_line(template_key, theme["lines"], _DRAMA_LINE_TAILS, rng, explicit_seed)
    action_i = rng.randrange(len(_DRAMA_ACTIONS))
    camera_i = rng.randrange(len(_DRAMA_CAMERAS))
    detail_i = rng.randrange(len(_DRAMA_DETAILS))
    ending_i = rng.randrange(len(_DRAMA_ENDINGS))
    variant_id = f"{template_key}-s{scene_i}l{line_i}t{tail_i}a{action_i}c{camera_i}d{detail_i}e{ending_i}"
    line_variant = f"{template_key}-L{line_i}T{tail_i}"
    prompt = (
        _base_prompt(theme, lang)
        + f"【本次剧情变体 {variant_id}，随机种子 {seed}，必须按此变体演，不要套用其他版本】"
        f"场景细节：{theme['scenes'][scene_i]}；{ _DRAMA_DETAILS[detail_i] }。"
        f"0-2秒：主角{ _DRAMA_ACTIONS[action_i] }；"
        f"1.5-5秒：主角逐字说出唯一台词「{line}」，口型与{"英语" if _normalize_drama_lang(lang)=="en" else "普通话中文"}台词同步，表情有层次；"
        f"4-6秒：{ _DRAMA_ENDINGS[ending_i] }。"
        f"镜头运动：{ _DRAMA_CAMERAS[camera_i] }。"
        f"动作与道具要自然适配场景，不要凭空出现不合场景的物品。"
        + _line_lock_text(line, lang)
    )
    return {
        "prompt": prompt, "theme_key": template_key, "theme_name": theme["name"],
        "variant_id": variant_id, "seed": seed,
        "line": line, "line_variant": line_variant,
    }


# 素描风格短剧模板：style -> {name, prompt}。整个世界保持该画风，人物才合理。
# style 取值与素描优化 sketch_style 一致：pencil/ink/anime/vivid（vivid=淡彩）
SKETCH_DRAMA_TEMPLATES = {
    "pencil": {
        "name": "铅笔素描短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是黑白铅笔素描世界：一本速写本活了过来，人物从纸面上走出，背景的街道/房间由铅笔线条和排线阴影实时生长勾勒，带纸纹质感。请根据主角形象自动创作一段6秒铅笔素描动画剧情：自行设计出场、动作和镜头运动，台词严格使用下方【唯一台词】逐字说出，带铅笔沙沙声等环境音和背景音乐，竖屏。全程保持黑白素描画风，不要变成真人或彩色，不要出现其他主要人物。",
    },
    "ink": {
        "name": "水墨短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸和发型完全一致。整个画面是中国水墨画世界：人物是水墨画中人，衣袂化成墨迹，背景是留白的山水、云雾和远山，雨落成墨点，墨色浓淡晕染。请根据主角形象自动创作一段6秒水墨江湖短剧剧情：自行设计场景、动作和镜头运动，台词严格使用下方【唯一台词】逐字说出，带风声雨声等环境音和古琴背景音乐，竖屏。全程保持水墨画风，不要变成真人实拍，不要出现其他主要人物。",
    },
    "anime": {
        "name": "动漫短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是国产动漫世界：人物是国漫主角，背景是动漫风格的校园/都市/街道，有速度线、花瓣或光影特写。请根据主角形象自动创作一段6秒国产动漫开场剧情：自行设计出场、动作和镜头运动，台词严格使用下方【唯一台词】按语言锁定逐字说出，绝对禁止日语等其他语言配音，带环境音和热血背景音乐，竖屏。全程保持国产动漫画风，不要变成真人实拍，不要出现其他主要人物。",
    },
    "vivid": {
        "name": "淡彩短剧",
        "prompt": "图1人物是唯一主角，保持图1人物的脸、发型和服装完全一致。整个画面是淡彩水彩绘本世界：柔和的水彩色彩、铅笔底稿线条、绘本翻页感，背景是午后街道或咖啡馆等治愈日常场景。请根据主角形象自动创作一段6秒淡彩绘本短剧剧情：自行设计出场、动作和镜头运动，台词严格使用下方【唯一台词】逐字说出，带环境音和轻柔背景音乐，竖屏。全程保持淡彩水彩画风，不要变成真人实拍，不要出现其他主要人物。",
    },
}
# 兼容别名
SKETCH_DRAMA_TEMPLATES["watercolor"] = SKETCH_DRAMA_TEMPLATES["vivid"]

# 发型立体展示 HAIR_SHOWCASE_V1：提取发型（无面容）给发型师研究，style='hair_showcase'
SKETCH_DRAMA_TEMPLATES["hair_showcase"] = {
    "name": "发型立体展示",
    "prompt": "图1是提取出的发型（只有发型、没有面容）。请把图1发型完整呈现在一个无面容的专业发型展示模特头/假发支架上，严格锁定发型的形状、长度、颜色、层次、卷度和发尾走向完全不变，不变形、不增减发量。纯色影棚背景，均匀柔和的专业布光。镜头围绕发型做360度缓慢水平旋转展示，同时轻微上下俯仰，从正面、侧面、背面、顶部多角度清晰展示发型轮廓、层次结构和发尾细节，方便发型师研究。6秒竖屏，画面稳定流畅。不要出现真人面孔、不要人物、不要台词、不要文字水印，可带轻柔背景音乐。",
}

# 素描随机变体池：只变场景/动作/台词/镜头，画风锁定句在组装时强制追加
_SKETCH_VARIANTS = {
    "pencil": {
        "scenes": ("速写本街道在纸面生长展开", "铅笔线条勾勒的雨夜小巷", "排线阴影构成的舞台追光"),
        "lines": ("我从纸上走出来了。", "这一笔，画的是我的人生。", "黑白世界，我也要发光。"),
        "lock": "全程严格保持黑白铅笔素描画风与纸纹质感，不要变成真人、不要上色。",
    },
    "ink": {
        "scenes": ("留白山水间云雾流动", "墨色远山下江面泛舟意境", "雨落成墨点的竹林"),
        "lines": ("江湖路远，墨里相逢。", "这一笔，写尽山河。", "心中有山水，处处是江湖。"),
        "lock": "全程严格保持中国水墨画风与留白意境，不要变成真人实拍、不要浓艳色彩。",
    },
    "anime": {
        "scenes": ("樱花飘落的校园坡道", "夕阳下的动漫都市天台", "速度线环绕的街道转角"),
        "lines": ("我的故事，现在开始！", "绝不放弃，这就是我的坚持！", "国漫主角，登场！"),
        "lock": "全程严格保持国产动漫画风，禁止日语等其他语言配音，不要变成真人实拍。",
    },
    "vivid": {
        "scenes": ("午后咖啡馆水彩光影", "绘本翻页般的治愈街道", "淡彩花园与微风"),
        "lines": ("今天也要温柔地发光。", "生活是本绘本，慢慢翻。", "换个发型，心情也晴了。"),
        "lock": "全程严格保持淡彩水彩绘本画风，不要变成真人实拍、不要浓艳油彩。",
    },
}
_SKETCH_VARIANTS["watercolor"] = _SKETCH_VARIANTS["vivid"]

_HAIR_SHOWCASE_VARIANTS = {
    "backgrounds": ("纯白影棚背景", "浅灰影棚背景", "奶油色影棚背景", "深灰影棚背景衬托发丝光泽"),
    "lights": ("均匀柔和的专业布光", "侧光强调层次与发尾走向", "顶光加轮廓光凸显卷度与蓬松度"),
    "cameras": (
        "镜头顺时针360度缓慢水平旋转并轻微俯仰",
        "镜头逆时针360度缓慢水平旋转并轻微俯仰",
        "镜头先推近发梢细节，再拉开环绕360度展示",
    ),
}


def build_sketch_drama_prompt(style, seed=None, lang="zh"):
    """素描/立体展示随机变体：画风锁定不变。未知 style 直接抛错，不静默降级。"""
    template = SKETCH_DRAMA_TEMPLATES.get(style)
    if template is None:
        raise ValueError(f"未知短剧风格: {style!r}（可选: {', '.join(SKETCH_DRAMA_TEMPLATES)}）")
    explicit_seed = seed is not None
    seed = _new_seed(seed)
    rng = _rng_for(f"sketch:{style}", seed)
    if style == "hair_showcase":
        bg_i = rng.randrange(len(_HAIR_SHOWCASE_VARIANTS["backgrounds"]))
        light_i = rng.randrange(len(_HAIR_SHOWCASE_VARIANTS["lights"]))
        cam_i = rng.randrange(len(_HAIR_SHOWCASE_VARIANTS["cameras"]))
        variant_id = f"hair_showcase-b{bg_i}l{light_i}c{cam_i}"
        line, line_variant = "", "hair_showcase-NONE"
        prompt = (
            template["prompt"]
            + f"【本次展示变体 {variant_id}，随机种子 {seed}】"
            f"背景：{_HAIR_SHOWCASE_VARIANTS['backgrounds'][bg_i]}；"
            f"布光：{_HAIR_SHOWCASE_VARIANTS['lights'][light_i]}；"
            f"镜头：{_HAIR_SHOWCASE_VARIANTS['cameras'][cam_i]}。"
            "再次锁定：只有发型、无面容、无人物、无台词，发型形状长度颜色层次卷度发尾完全不变。"
        )
    else:
        pool = _SKETCH_VARIANTS[style]
        scene_i = rng.randrange(len(pool["scenes"]))
        line_i, tail_i, line = _pick_line(f"sketch:{style}", pool["lines"], _SKETCH_LINE_TAILS, rng, explicit_seed)
        line_variant = f"{style}-L{line_i}T{tail_i}"
        action_i = rng.randrange(len(_DRAMA_ACTIONS))
        camera_i = rng.randrange(len(_DRAMA_CAMERAS))
        variant_id = f"{style}-s{scene_i}l{line_i}t{tail_i}a{action_i}c{camera_i}"
        prompt = (
            template["prompt"]
            + f"【本次剧情变体 {variant_id}，随机种子 {seed}，必须按此变体演，不要套用其他版本】"
            f"场景：{pool['scenes'][scene_i]}。0-2秒主角{_DRAMA_ACTIONS[action_i]}；"
            f"1.5-5秒逐字说出唯一台词「{line}」，口型同步；"
            f"4-6秒{_DRAMA_ENDINGS[rng.randrange(len(_DRAMA_ENDINGS))]}。"
            f"镜头运动：{_DRAMA_CAMERAS[camera_i]}。{pool['lock']}"
            "不要文字、不要水印，如有字幕只能与配音语言一致，不要出现其他清晰的主要人物。"
            + _line_lock_text(line, lang)
        )
    return {
        "prompt": prompt, "theme_key": style, "theme_name": template["name"],
        "variant_id": variant_id, "seed": seed,
        "line": line, "line_variant": line_variant,
    }


class DramaNotConfigured(Exception):
    """保留兼容：节点已写死，正常不会触发"""


def is_configured():
    return True


def _fetch_node_info_list(api_key):
    """自动拉取应用当前 nodeInfoList（作者改节点后自适应）。失败返回 None。"""
    import requests
    try:
        resp = requests.get(
            "https://www.runninghub.cn/api/webapp/apiCallDemo",
            params={"webappId": WEBAPP_ID, "apiKey": api_key},
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
        )
        data = resp.json()
        nodes = (data.get("data") or {}).get("nodeInfoList") or data.get("nodeInfoList")
        if nodes:
            print(f"🎬 自动取节点成功: {[(n.get('nodeId'), n.get('fieldName')) for n in nodes]}")
            return nodes
        print(f"⚠️ 自动取节点无数据: {str(data)[:300]}")
    except Exception as e:
        print(f"⚠️ 自动取节点失败: {e}")
    return None


def _is_retryable_error(error_msg):
    """检查错误是否可重试"""
    error_str = str(error_msg).lower()
    for keyword in RETRYABLE_ERRORS:
        if keyword.lower() in error_str:
            return True
    return False


def generate_drama(image_path, template_key=None, style=None, lang="zh"):
    """生成短剧。DRAMA_REPO_V1：每次随机组装剧情变体+唯一随机种子。

    未知主题/未知风格直接抛 ValueError，不静默降级到默认主题。
    style 合法时 template_key 可为空（素描/立体展示只传 style）；
    但同时传了未知 template_key 仍报错，避免调用方传错还以为生效。
    变体在重试前组装一次，重试复用同一变体与同一种子。
    """
    if style:
        if template_key and template_key not in DRAMA_TEMPLATES:
            raise ValueError(f"未知短剧主题: {template_key!r}")
        built = build_sketch_drama_prompt(style, lang=lang)
    elif template_key:
        built = build_drama_prompt(template_key, lang=lang)
    else:
        raise ValueError("请选择短剧主题或风格")
    prompt_text = built["prompt"]
    drama_seed = built["seed"]
    logger.info(
        "🎬 DRAMA_REPO_V1 theme=%s name=%s variant=%s seed=%s",
        built["theme_key"], built["theme_name"], built["variant_id"], drama_seed,
    )
    print(f"🎬 DRAMA_REPO_V1 theme={built['theme_key']} variant={built['variant_id']} seed={drama_seed}")
    logger.info(
        "🎬 %s theme=%s variant=%s line_variant=%s line=%s seed=%s",
        DRAMA_LINE_VERSION, built["theme_key"], built["variant_id"],
        built.get("line_variant"), built.get("line"), drama_seed,
    )
    print(f"🎬 {DRAMA_LINE_VERSION} {DRAMA_LANG_VERSION} lang={_normalize_drama_lang(lang)} theme={built['theme_key']} line_variant={built.get('line_variant')} line={built.get('line')}")

    # 直接使用 requests，不依赖 runninghub_sdk
    import requests
    api_key = os.getenv("RUNNINGHUB_API_KEY")
    if not api_key:
        raise ValueError("未找到 RUNNINGHUB_API_KEY")

    last_error = None
    for attempt in range(DRAMA_MAX_RETRIES):
        if attempt > 0:
            print(f"🔄 第 {attempt + 1} 次重试（共 {DRAMA_MAX_RETRIES} 次）...")
            logger.info(f"🎬 DRAMA 重试 {attempt + 1}/{DRAMA_MAX_RETRIES}")
            time.sleep(DRAMA_RETRY_DELAY)

        try:
            # 上传图片
            print(f"📤 上传图片到 RunningHub: {image_path}")
            with open(image_path, "rb") as f:
                resp = requests.post(
                    "https://www.runninghub.cn/openapi/v2/media/upload/binary",
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": f},
                    timeout=60,
                )
            data = resp.json()
            if data.get("code") != 0:
                raise Exception(f"图片上传失败: {data}")
            image_url = data.get("data", {}).get("download_url")
            print(f"   ✅ 图片已上传: {image_url[:60]}...")

            prompt = prompt_text

            fetched = None
            for _ in range(3):
                fetched = _fetch_node_info_list(api_key)
                if fetched:
                    break
            if not fetched:
                print("🎬 DRAMA_V2 自动取节点3次失败，用写死节点继续")
            node_info_list = []
            if fetched:
                print(f"✅ 自动获取到 {len(fetched)} 个节点，使用动态节点")
                # 以应用当前节点为准：默认值原样回传，只覆盖图片/提示词/时长/画幅/种子
                # 必须传递所有节点，包括音频节点（即使值为"None"）
                for n in fetched:
                    node_id = str(n.get("nodeId"))
                    field = n.get("fieldName")
                    original_value = n.get("fieldValue")
                    value = original_value
                    # 覆盖需要修改的字段
                    if field == "image":
                        value = image_url
                        print(f"  替换图片节点: {node_id}")
                    elif field == "text" and isinstance(value, str) and len(value) > 50:
                        value = prompt
                        print(f"  替换提示词节点: {node_id}")
                    elif field == "value" and node_id == NODE_DURATION:
                        value = str(DRAMA_DURATION)
                        print(f"  替换时长节点: {node_id}")
                    elif field == "aspect_ratio":
                        value = DRAMA_ASPECT
                        print(f"  替换画幅节点: {node_id}")
                    elif field == "seed":
                        value = str(drama_seed)
                        print(f"  替换种子节点: {node_id}")
                    # 音频节点直接传递，不跳过（API要求所有节点都必须存在）
                    node_info_list.append({"node_id": node_id, "field_name": field, "field_value": value})
            else:
                # 备用：完整节点列表（包含音频节点）
                node_info_list = [
                    # 9个图片槽位
                    {"node_id": node_id, "field_name": "image", "field_value": image_url}
                    for node_id in NODE_IMAGE_SLOTS
                ]
                node_info_list += [
                    # 索引节点
                    {"node_id": "155", "field_name": "index", "field_value": "1"},
                    {"node_id": "324", "field_name": "index", "field_value": "1"},
                    {"node_id": "277", "field_name": "index", "field_value": "0"},
                    {"node_id": "117", "field_name": "index", "field_value": "1"},
                    {"node_id": "159", "field_name": "index", "field_value": "0"},
                    {"node_id": "244", "field_name": "index", "field_value": "0"},
                    {"node_id": "415", "field_name": "index", "field_value": "0"},
                    # 值节点
                    {"node_id": NODE_DURATION, "field_name": "value", "field_value": str(DRAMA_DURATION)},
                    {"node_id": "172", "field_name": "value", "field_value": "根据图像识别适合他的酷炫感和节奏感。"},
                    # 提示词
                    {"node_id": NODE_PROMPT, "field_name": "text", "field_value": prompt},
                    # LoRA
                    {"node_id": "442", "field_name": "lora_name", "field_value": "H3电影感V2.0.safetensors"},
                    {"node_id": "442", "field_name": "strength_model", "field_value": "0.6"},
                    # 画幅和种子
                    {"node_id": NODE_ASPECT_RATIO, "field_name": "aspect_ratio", "field_value": DRAMA_ASPECT},
                    {"node_id": "393", "field_name": "seed", "field_value": str(drama_seed)},
                    # 音频节点（必须包含，即使值为"None"）
                    {"node_id": "116", "field_name": "audio", "field_value": "None"},
                    {"node_id": "135", "field_name": "audio", "field_value": "None"},
                    {"node_id": "136", "field_name": "audio", "field_value": "None"},
                ]

            # 发送全部节点，只覆盖需要修改的字段（图片/提示词/时长/画幅/种子）
            # 不剔除任何节点，避免工作流缺少必要组件（VAE、采样器等）
            payload_nodes = [
                {"nodeId": n["node_id"], "fieldName": n["field_name"], "fieldValue": n["field_value"]}
                for n in node_info_list
            ]
            print(f"🎬 DRAMA_V2 直连提交 app={WEBAPP_ID} nodes={len(payload_nodes)}个")
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
            
            # 提交任务（最多重试3次节点不匹配问题）
            data = {}
            for submit_attempt in range(3):
                body = {"nodeInfoList": payload_nodes, "instanceType": "plus", "usePersonalQueue": "false"}
                resp = requests.post(
                    f"https://www.runninghub.cn/openapi/v2/run/ai-app/{WEBAPP_ID}",
                    json=body, headers=headers, timeout=60,
                )
                data = resp.json()
                print(f"🎬 提交尝试 {submit_attempt+1}: {data}")
                
                error_code = str(data.get("errorCode", ""))
                if error_code == "803":
                    print(f"   节点不匹配，移除有问题的节点重试...")
                    # 移除不存在的节点后重试
                    error_msg = data.get("errorMessage", "")
                    import re
                    match = re.search(r"nodeId=(\d+)", error_msg)
                    if match:
                        bad_node = match.group(1)
                        payload_nodes = [n for n in payload_nodes if n["nodeId"] != bad_node]
                        print(f"   移除节点 {bad_node}，剩余 {len(payload_nodes)} 个")
                        continue
                if not error_code or error_code == "0":
                    break
                break
            
            print(f"🎬 DRAMA_V2 最终响应: {str(data)[:500]}")
            logger.info(f"🎬 DRAMA_V2 最终响应：{str(data)[:500]}")
            task_id = data.get("taskId") or (data.get("data") or {}).get("taskId")
            if not task_id:
                raise Exception(f"短剧任务提交失败: {str(data)[:300]}")

            start = time.time()
            poll_network_errors = 0  # 连续网络错误计数
            while time.time() - start < 1200:  # 20 分钟超时
                # 轮询时增加网络错误重试（DRAMA_POLL_FIX_V1）
                q = None
                for poll_attempt in range(3):
                    try:
                        q = requests.post(
                            "https://www.runninghub.cn/openapi/v2/query",
                            json={"taskId": task_id}, headers=headers, timeout=60,
                        ).json()
                        poll_network_errors = 0  # 成功则重置计数
                        break
                    except Exception as poll_err:
                        poll_network_errors += 1
                        print(f"🎬 DRAMA_V2 轮询网络错误 ({poll_attempt+1}/3): {type(poll_err).__name__}", flush=True)
                        if poll_attempt < 2:
                            time.sleep(5 * (poll_attempt + 1))  # 5s, 10s
                        # 连续 9 次网络错误（3轮 x 3次）则认为网络不可用
                        if poll_network_errors >= 9:
                            raise Exception(f"轮询网络持续不可用: {type(poll_err).__name__}")
                        continue
                
                if q is None:
                    # 3 次轮询都失败，等待后继续下一轮
                    print(f"🎬 DRAMA_V2 轮询失败，等待后重试...", flush=True)
                    time.sleep(30)
                    continue
                
                status = q.get("status") or (q.get("data") or {}).get("status")
                elapsed = int(time.time() - start)
                print(f"🎬 DRAMA_V2 状态: {status} (已等待 {elapsed}秒)", flush=True)
                if status == "SUCCESS":
                    results = q.get("results") or (q.get("data") or {}).get("results") or []
                    for r in results:
                        if r.get("url"):
                            print(f"🎬 DRAMA_V2 用量: {q.get('usage')}")
                            return r["url"]
                    raise Exception("短剧生成完成但未返回视频地址")
                if status in ("FAILED", "FAIL", "ERROR"):
                    # 记录完整响应以便调试
                    logger.info(f"🎬 DRAMA_V2 失败完整响应：{str(q)}")
                    print(f"🎬 DRAMA_V2 失败完整响应：{str(q)}")
                    failed_reason = q.get('failedReason') or {}
                    error_msg = failed_reason.get('exception_message') or q.get('errorMessage') or str(q)[:300]
                    
                    # 检查是否可重试
                    if _is_retryable_error(error_msg) and attempt < DRAMA_MAX_RETRIES - 1:
                        print(f"⚠️ 检测到可重试错误: {error_msg[:100]}")
                        last_error = error_msg
                        break  # 跳出 while 循环，进入下一次 for 重试
                    else:
                        raise Exception(f"短剧任务失败：{error_msg}")
                time.sleep(30)  # 30秒轮询一次，适合长时间任务
            else:
                # while 循环正常结束（超时）
                timeout_msg = "短剧生成超时（1200秒）"
                if attempt < DRAMA_MAX_RETRIES - 1:
                    print(f"⚠️ {timeout_msg}，准备重试...")
                    last_error = timeout_msg
                    continue
                raise Exception(timeout_msg)
                
        except Exception as e:
            error_msg = str(e)
            logger.error(f"❌ 短剧生成异常: {error_msg}")
            
            # 检查是否可重试的错误
            if _is_retryable_error(error_msg) and attempt < DRAMA_MAX_RETRIES - 1:
                print(f"⚠️ 检测到可重试错误: {error_msg[:100]}")
                last_error = error_msg
                continue
            else:
                raise
    
    # 所有重试都失败
    raise Exception(f"短剧生成失败（已重试 {DRAMA_MAX_RETRIES} 次）: {last_error}")
