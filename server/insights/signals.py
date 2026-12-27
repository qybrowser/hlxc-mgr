"""Measure concrete activities locally. Only counts and fixed activity labels leave the server."""

import re
from collections import Counter, defaultdict

WORK = {
    "报表汇总": ("报表", "周报", "月报", "日报", "数据汇总"),
    "对账结算": ("对账", "核账", "对帐", "结算单", "核销"),
    "订单与售后": ("订单处理", "异常订单", "售后服务", "售后处理", "退换货", "退款"),
    "客服与工单": ("工单", "在线客服", "客诉", "客户投诉", "客服话术"),
    "线索跟进": ("客户跟进", "跟进客户", "销售线索", "客户线索", "客户回访", "客户跟踪"),
    "内容投放": ("内容发布", "内容分发", "多平台发布", "图文发布", "账号矩阵", "广告投放"),
    "简历与面试安排": ("简历筛选", "筛选简历", "面试安排", "面试邀约", "安排面试"),
    "库存与补货": ("库存管理", "库存盘点", "补货", "库存预警"),
    "标注与质检": ("数据标注", "数据清洗", "数据质检", "质量抽检"),
    "软件测试": ("测试用例", "回归测试", "自动化测试", "接口测试"),
    "资料与数据录入": ("数据录入", "信息录入", "资料审核", "录入系统", "资料整理"),
    "指标监控": ("指标监控", "数据监控", "监控指标", "异常监控", "指标体系"),
    "AI 辅助工作": ("ai工具", "ai提效", "ai辅助", "ai赋能", "ai工作流"),
}
NEEDS = {
    "询问价格": ("价格", "收费", "费用", "多少钱", "报价"),
    "询问材料": ("材料", "证件", "手续", "准备什么"),
    "询问时效": ("多久", "多长时间", "几天", "加急"),
    "地址限制": ("地址", "异地", "场地", "办公室"),
    "办理步骤": ("如何", "怎么办", "怎么弄", "流程"),
    "希望有人代办": ("代办", "帮忙办", "帮我办", "代理"),
}
GUIDES = {
    "opportunity": "指出最值得验证的具体商机。标题写给哪类人做什么产品，正文说清工作环节、切入功能、为何优先和现有替代方式。验证付费意愿，不能把招聘等同采购。",
    "detail": "寻找被忽视的差异。标题直接说明常规判断会漏掉什么，正文给出对照、影响和可能反例。优先看标题遗漏、任务共现或集中度。禁止把出现‘异常’‘细节’等字眼当成发现。",
    "operations": "明确一个产品运营环节及改法。说明面向谁、目前应核实的障碍、具体改动、对照试验和判断是否采纳的指标。若缺产品或转化数据，请把建议写成待验证实验，不能断言已有运营表现。",
    "action": "按优先级给出可立即开展的工作，写清产出、执行顺序和停止或继续的判断标准。",
    "general": "直接回答用户提问，结合可核实的业务现象，给出明确判断和可执行建议。",
}


def focus_for(question, focus):
    if focus != "general":
        return focus
    for kind, phrases in (
        ("detail", ("容易被忽略", "容易忽略", "被忽视", "反常现象")),
        (
            "operations",
            (
                "产品运营最值得先改",
                "复盘运营",
                "改进运营",
                "运营改进",
                "改进产品",
                "哪些订单需要先复核",
                "检查交付问题",
                "复核优先级",
            ),
        ),
        ("action", ("验收方法", "制定行动计划")),
        ("opportunity", ("适合开发成软件", "潜在客户、产品切入点", "可验证的需求和内容选题")),
    ):
        if any(p in question for p in phrases):
            return kind
    return "general"


def topics(text, mapping):
    text = re.sub(r"\s+", "", text.casefold())
    return [topic for topic, words in mapping.items() if any(word in text for word in words)]


class Signals:
    def __init__(self, workflow):
        self.key = workflow
        self.count = Counter()
        self.entities = defaultdict(set)
        self.examples = defaultdict(list)

    def observe(self, row, stamp):
        key = self.key
        data = row["data"]

        def record(kind, label, entity=None):
            item = (kind, label)
            self.count[item] += 1
            if entity is not None:
                self.entities[item].add(entity)
            if len(self.examples[item]) < 3:
                self.examples[item].append(row["id"])
                stamp(row)

        if key == "boss.recruitment":
            desc = topics(row["description"] or "", WORK)
            title = topics(row["title"] or "", WORK)
            for topic, aliases in {
                "软件测试": ("测试", "QA"),
                "报表汇总": ("报表", "报表汇总"),
                "对账结算": ("对账", "结算"),
                "客服与工单": ("客服", "工单"),
                "AI 辅助工作": ("AI", "人工智能"),
            }.items():
                if any(word.casefold() in (row["title"] or "").casefold() for word in aliases):
                    title.append(topic)
            company = row["company_id"]
            for i, task in enumerate(desc):
                record("职责提及", task, company)
                if task not in title:
                    record("只查标题会漏掉", task, company)
                for other in desc[i + 1 :]:
                    record("同一岗位同时提及", task + "和" + other, company)
        elif key == "social.prospects":
            for topic in topics(data.get("content") or "", NEEDS):
                user = (row["account_id"], row["user_ref"])
                record("评论提及", topic, user)
                if data.get("status") == "intent":
                    record("意向评论提及", topic, user)
        elif key == "pdd.appeals":
            order = (row["account_id"], row["order_id"])
            if row["status"] in ("rejected", "failed", "pending"):
                label = {"rejected": "未通过", "failed": "执行失败", "pending": "待核验"}[row["status"]]
                record(
                    "需要复核", label + ("，有图片" if data.get("pictures") else "，未记录图片"), order
                )
        elif key == "media.drafts":
            platform = {"xiaohongshu": "小红书", "douyin": "抖音"}.get(data.get("目标平台"), "其他平台")
            record(
                "发布环节",
                platform
                + " · "
                + str(data.get("类型") or "未标明类型")
                + " · "
                + str(data.get("状态") or "状态未知"),
            )

    def results(self):
        result = []
        for kind in dict.fromkeys(k for k, _ in self.count):
            groups = [key for key in self.count if key[0] == kind]
            groups.sort(key=lambda k: (len(self.entities[k]), self.count[k]), reverse=True)
            for item in groups[:5]:
                _, label = item
                n = self.count[item]
                caption = f"{kind}「{label}」的记录有 {n} 条"
                if self.key == "boss.recruitment":
                    caption = f"{n} 条职位描述提到「{label}」"
                    if kind == "只查标题会漏掉":
                        caption = f"{n} 条职位的描述提到「{label}」，标题没出现同类词"
                    elif kind == "同一岗位同时提及":
                        caption = f"{n} 条职位描述同时提到{label}"
                amount = len(self.entities[item])
                if amount:
                    unit = {
                        "boss.recruitment": "家公司",
                        "social.prospects": "名用户（按账号去重）",
                        "pdd.appeals": "个订单",
                    }[self.key]
                    caption += f"，涉及 {amount} {unit}"
                result.append({"caption": caption, "ids": self.examples[item]})
        return result
