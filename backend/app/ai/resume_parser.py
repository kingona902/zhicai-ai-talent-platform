# -*- coding: utf-8 -*-
"""简历文本的清洗与字段抽取（方案 B：强化版规则降级）。

为什么需要强化
-------------
原先的正则只认「姓名：张三」「年龄：32」这种**带标签的格式化简历**，
遇到真实世界的自由文本（如「张明 男｜23岁」）全军覆没。

本模块针对中文简历的**常见非结构化形态**做了增强：

==================  ======================================================
增强点              覆盖的写法
==================  ======================================================
姓名                姓名：X / 姓名 X / 「X 男｜23岁」/ 行首孤立姓名
性别                性别：男 / 「男｜23岁」/ 「女，28」
年龄                年龄：32 / 「23岁」/ 1995年3月生 / 32 周岁
电话                1[3-9]xxxxxxxxx / +86 前缀 / 空格分隔
邮箱                标准邮箱
学历                博士/硕士/本科/大专 + 「学历：本科」
院校                毕业院校：X / X大学 / X学院
专业                专业：X / 「XX专业」
工作年限            8年工作经验 / 工作年限：8年 / 8 年经验
==================  ======================================================

同时提供 ``clean_resume_text``：去掉 markdown 标记、项目符号、
分隔线、表情等噪声，让后续抽取更稳。

设计原则
--------
* **宁可不抽，不要抽错**：置信度低的字段返回空，由人工补全；
* 全部为纯函数、无外部依赖、无网络调用；
* 每条规则都带注释说明它覆盖的写法，便于后续维护。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

# ---------------------------------------------------------------------------
# 文本清洗
# ---------------------------------------------------------------------------

def _flatten_md_tables(text: str) -> str:
    """把 markdown 表格压平成「单元格 | 单元格」的纯文本行。

    简历常把基本信息做成两列表格::

        | 姓名 | 李四 |
        | 年龄 | 30   |

    压平成 ``姓名 李四`` 这类行后，各字段正则才能命中。
    """
    out_lines: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s.startswith("|") or s.count("|") < 2:
            out_lines.append(line)
            continue
        # 跳过分隔行 |---|---|
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        cells = [c for c in cells if c]
        if not cells:
            continue
        out_lines.append("  ".join(cells))
    return "\n".join(out_lines)


def _flatten_html_tables(text: str) -> str:
    """把 HTML 表格（``<table><tr><td>姓名</td><td>张三</td>``）压平成一格一行。

    有些招聘平台导出的简历是 HTML 表格，MinerU 也会原样保留 ``<table>``。
    若不处理，整份简历会被当成**一行超长文本**，姓名/年龄等「行首孤立词」
    规则全部失效——这是「上传后什么都解析不出来」的主要成因之一。

    压平规则：同一 ``<tr>`` 内的单元格用两个空格连接（与 markdown 表格
    压平口径一致，便于 ``(?:姓\\s*名)\\s{1,4}(X)`` 这类规则命中）。
    """
    if "<table" not in text.lower():
        return text

    def _row(m: "re.Match[str]") -> str:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", m.group(0), flags=re.S | re.I)
        cleaned = [re.sub(r"<[^>]+>", "", c).strip() for c in cells]
        cleaned = [c for c in cleaned if c]
        return "  ".join(cleaned)

    t = re.sub(r"<tr[^>]*>.*?</tr>", _row, text, flags=re.S | re.I)
    # 残留的表格骨架标签（含未闭合的）统一换成换行，避免粘成一行
    t = re.sub(r"</?(?:table|thead|tbody|tfoot|tr|td|th)[^>]*>", "\n", t, flags=re.I)
    return t


def clean_resume_text(text: str) -> str:
    """去掉简历里的 markdown / 符号噪声，保留语义内容。

    清洗项：
    * HTML 表格压平、残留 HTML 标签
    * markdown 标题/加粗/斜体标记（#、**、*）
    * 项目符号（·、•、-、*、+ 开头）
    * 分隔线（---、===、***）
    * 全角/半角箭头、方框符号
    * 多余空白行
    """
    if not text:
        return ""
    t = text.replace("\r\n", "\n").replace("\r", "\n")

    # HTML 表格先压平（否则单元格里的 <td> 会把整份简历粘成一行）
    t = _flatten_html_tables(t)
    # markdown 表格压平（必须在去分隔线之前做，否则 |---|---| 会被误当分隔线）
    t = _flatten_md_tables(t)
    # markdown 行首标题
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    # 加粗/斜体
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", t)
    # 分隔线
    t = re.sub(r"^\s{0,3}([-*_=]\s*){3,}$", "", t, flags=re.M)
    # 项目符号（保留内容）
    t = re.sub(r"^\s{0,3}[·•]\s*", "", t, flags=re.M)
    t = re.sub(r"^\s{0,3}[-*+]\s+(?=\S)", "", t, flags=re.M)
    # 常见装饰符号
    t = re.sub(r"[◆◇■□▲△●○★☆→⇒➤➜]", "", t)
    # 招聘平台导出的占位/水印文案（不含信息量，且会干扰姓名识别）
    t = re.sub(r"点击此处联系候选人|点击此处联系|点击联系候选人", " ", t)
    # MinerU 图片占位（![image](url) / !image(url)）整行删除
    t = re.sub(r"^\s*!\[?image\]?\([^)\n]*\)\s*$", "", t, flags=re.M)
    # HTML 上下标标签（MinerU 转换残留，如 <sub>H</sub><sup>3</sup>）
    t = re.sub(r"</?(?:sub|sup|b|i|u|span|div|br)\s*/?>", "", t, flags=re.I)
    # 方括号包裹的短标记（如 [项目经历] 保留内容）
    t = re.sub(r"[【\[]([^\]】\n]{1,20})[】\]]", r"\1", t)
    # 压缩空行
    t = re.sub(r"\n{3,}", "\n\n", t)
    # 去行尾空白
    t = "\n".join(line.rstrip() for line in t.split("\n"))
    return t.strip()


# ---------------------------------------------------------------------------
# 字段抽取
# ---------------------------------------------------------------------------

#: 中文姓氏 + 名字的通用模式（2-4 字）
_CN_NAME = r"[\u4e00-\u9fa5]{2,4}"

#: 明显不是名字的词（栏目名、章节标题等）
_NAME_BLACKLIST = {
    "个人简历", "求职意向", "基本信息", "自我介绍", "工作经历", "教育经历",
    "项目经验", "专业技能", "荣誉证书", "自我评价", "联系方式", "个人信息",
    "简历", "主修课程", "校内经历", "实习经历", "技能证书", "资格证书",
    "教育背景", "工作背景", "技能特长", "兴趣爱好", "获奖情况", "培训经历",
    "语言能力", "项目经历", "工作业绩", "离职原因", "期望薪资", "到岗时间",
    "政治面貌", "婚姻状况", "健康状况", "籍贯", "民族", "住址", "现居住地",
    "个人优势", "核心优势", "职业规划", "求职目标", "应聘职位", "基本信息",
    "个人信息", "联系方式", "教育信息", "工作履历", "项目描述", "技能清单",
}

#: 名字里不可能出现的词素（命中即判定为栏目名而非姓名）
_NAME_STOPWORDS = (
    "证书", "背景", "经历", "信息", "方式", "技能", "能力", "项目", "评价",
    "意向", "简历", "课程", "资格", "教育", "工作", "联系", "基本", "自我",
    "荣誉", "专业", "培训", "语言", "兴趣", "特长", "爱好", "获奖", "情况",
    "概况", "业绩", "目标", "职位", "薪资", "时间", "地址", "面貌", "状况",
    "能力", "优势", "规划", "描述", "清单", "历", "表", "述",
)


#: 含这些**子串**的一律不是人名（都是明显的占位/测试/口语词，真人名不会包含）
_NAME_DENY_SUBSTR = ("测试", "示例", "样例", "演示", "占位", "你好", "您好", "谢谢")

#: 常见口语/寒暄/非人名词汇（整串精确匹配）
_NAME_DENY_WORDS = {
    "你好", "您好", "谢谢", "多谢", "再见", "请问", "各位", "大家",
    "简历", "附件", "文件", "文档", "内容",
    "以上", "如下", "以下", "备注", "说明", "注意", "提示", "总计", "合计",
    "暂无", "无", "空", "未知", "保密", "其他", "其它",
}


def is_likely_name(cand: str) -> bool:
    """判断一个 2-4 字中文串是否可能是人名（供规则与 LLM 结果校验共用）。

    排除：黑名单栏目名、含栏目词素的串、含常见机构/职位词的串、
    口语寒暄词、测试占位词、以及明显是占位符的串。
    """
    if not cand or not (2 <= len(cand) <= 4):
        return False
    if cand in _NAME_BLACKLIST or cand in _NAME_DENY_WORDS:
        return False
    if any(w in cand for w in _NAME_DENY_SUBSTR):
        return False
    if any(w in cand for w in _NAME_STOPWORDS):
        return False
    if any(w in cand for w in ("公司", "大学", "学院", "部门", "岗位", "学校", "中心", "集团", "银行", "医院")):
        return False
    # 连续重复字（如「等等」「信息信息」）不像名字
    if len(set(cand)) == 1:
        return False
    return True


#: 兼容内部旧名
_is_likely_name = is_likely_name


def extract_name(text: str) -> str:
    """姓名抽取，按优先级覆盖多种写法。

    1. 「姓名：X」/「姓名 X」/「NAME: X」等**显式标签**（最可靠）
    2. 「X 点击此处联系候选人」（招聘平台导出简历的固定版式）
    3. 「X 男｜23岁」/「X，男，32岁」紧凑写法
    4. 孤立 2-4 字行（按位置评分取最优，排除栏目名）

    关键点：必须排除「资格证书」「教育背景」这类**栏目名**——
    它们在视觉上同样是「一行 2-4 个中文字」，旧实现会误判成姓名。
    """
    # 1) 显式标签（含「姓 名」「名字」「NAME」，允许中间有空格/冒号）
    #    标签后可能跟连字符分隔的说明，如「李明轩-应聘Java」「测试用-李明轩」。
    #    **必须逐段判断**：不能把整串拼起来判长度（拼完 6 字必然超限，姓名
    #    直接被丢掉），也不能只取前 4 个字（会把「测试用-李明轩」截成
    #    「测试用-」）。按分隔符切段，取第一个「像人名」的段。
    m = re.search(
        r"(?:姓\s*名|名\s*字|NAME|Name)\s*[:：]?\s*[\-—–_|｜\s]{0,3}\s*("
        + _CN_NAME + r"(?:[\-—–_][\u4e00-\u9fa5]{1,4})*)",
        text,
    )
    if m:
        for seg in re.split(r"[\-—–_]", m.group(1)):
            seg = seg.strip()
            if 2 <= len(seg) <= 4 and is_likely_name(seg):
                return seg

    # 2) 招聘平台导出：「张三 点击此处联系候选人」
    m = re.search(
        r"^\s*(" + _CN_NAME + r")\s*(?:点击此处联系|点击联系|联系候选人)", text, flags=re.M,
    )
    if m and is_likely_name(m.group(1)):
        return m.group(1)

    # 2a) 表格压平后的「姓名  张三」（双空格分隔）
    m = re.search(
        r"(?:姓\s*名|名\s*字)\s{1,4}(" + _CN_NAME + r")", text,
    )
    if m and is_likely_name(m.group(1)):
        return m.group(1)

    # 2b) 「X 男｜23岁」/「李思颖 女，28」/「张三 男 25岁」紧凑写法
    #     分隔符与「岁」都可省略，但必须紧跟性别，避免误吃正文
    m = re.search(
        r"^\s*(" + _CN_NAME + r")\s*(?:男|女)\s*(?:[｜|,，/]\s*)?(?:\d{1,2}\s*(?:岁|周岁)?\s*$|\d{1,2}\s*岁|$)",
        text, flags=re.M,
    )
    if m and is_likely_name(m.group(1)):
        return m.group(1)

    # 3)/4) 孤立行评分：越靠前越可能是姓名；2-3 字优先（中文姓名主流）
    #      但必须有「佐证」——全文得有一段像简历的内容（联系方式/学历/经历），
    #      否则「你好」这种纯寒暄也会被当成姓名。
    has_resume_signal = bool(
        re.search(r"1[3-9]\d{9}", text)
        or re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
        or re.search(r"大学|学院|学校|公司|工作|经历|教育|学历|专业|岁|男|女", text)
    )
    if not has_resume_signal:
        return ""

    best: tuple[float, str] | None = None
    lines = text.split("\n")
    for idx, line in enumerate(lines):
        s = line.strip()
        if not s or len(s) > 12:
            continue
        m = re.fullmatch(r"(" + _CN_NAME + r")", s)
        if not m:
            continue
        cand = m.group(1)
        if not is_likely_name(cand):
            continue
        # 评分：位置越靠前分越高；长度 2-3 字加分；紧跟「男/女/年龄」加分
        score = 100.0 - idx * 2.0
        if len(cand) in (2, 3):
            score += 8.0
        tail = "\n".join(lines[idx + 1 : idx + 3])
        if re.search(r"(?:男|女|\d{2}\s*岁|点击此处联系)", tail):
            score += 10.0
        if best is None or score > best[0]:
            best = (score, cand)
    return best[1] if best else ""


def extract_gender(text: str) -> str:
    """性别：性别：男 / 「男｜23岁」/ 「女，28」/ 「男性」「女性」。

    招聘平台导出简历常在「基本信息」里用竖线分隔：``男 | 27岁 | 工作5年 | 本科``。
    """
    m = re.search(r"(?:性\s*别|性别)\s*[:：]?\s*(男|女)", text)
    if m:
        return "male" if m.group(1) == "男" else "female"
    # 紧凑写法：姓名后紧跟性别
    m = re.search(r"[\u4e00-\u9fa5]{2,4}\s*(男|女)\s*[｜|,，]", text)
    if m:
        return "male" if m.group(1) == "男" else "female"
    # 竖线分隔的基本信息行：「男 | 27岁(1997年7月) | 工作5年 | 本科」
    m = re.search(r"(?:^|\n)\s*(男|女)\s*[|｜]", text)
    if m:
        return "male" if m.group(1) == "男" else "female"
    # 「男，28岁」/「女 26」
    m = re.search(r"(?:^|[\s,，])(男|女)(?=\s*[,，]|\s*\d)", text, flags=re.M)
    if m:
        return "male" if m.group(1) == "男" else "female"
    return ""


def _pipe_basic_info(text: str) -> Dict[str, str]:
    """解析招聘平台导出的「基本信息」竖线行。

    形如：``男 | 27岁(1997年7月) | 工作5年 | 本科 | 在职-正在找工作``
    这类行信息密度极高，单靠逐字段正则会互相干扰，先整体切分再好取。
    """
    out: Dict[str, str] = {}
    for line in text.split("\n"):
        s = line.strip()
        if s.count("|") < 2 and s.count("｜") < 2:
            continue
        parts = [p.strip() for p in re.split(r"[|｜]", s) if p.strip()]
        if len(parts) < 2:
            continue
        for p in parts:
            if p in ("男", "女") and "gender" not in out:
                out["gender"] = p
            elif "岁" in p and "age" not in out:
                m = re.search(r"(\d{2})\s*岁", p)
                if m:
                    out["age"] = m.group(1)
            elif "工作" in p and ("年" in p) and "work_years" not in out:
                m = re.search(r"(\d{1,2})\s*年", p)
                if m:
                    out["work_years"] = m.group(1)
            elif p in ("博士", "硕士", "本科", "大专", "高中", "中专", "研究生") and "education" not in out:
                out["education"] = p
            elif re.fullmatch(r"(?:19|20)\d{2}\s*[年./\-]\s*\d{1,2}", p) and "birth" not in out:
                out["birth"] = p
    return out


def extract_age(text: str) -> Any:
    """年龄：年龄：32 / 「23岁」/ 1995年3月生 / 32 周岁。

    优先级：显式年龄 > 出生年月推算 > 「N岁」。
    """
    from datetime import date

    # 1) 显式「年龄：32」
    m = re.search(r"(?:年\s*龄)\s*[:：]?\s*(\d{2})\b", text)
    if m:
        v = int(m.group(1))
        return v if 16 <= v <= 70 else None

    # 2) 出生年月：1995年3月生 / 1995.03 出生
    m = re.search(r"(\d{4})\s*[年./\-]\s*(\d{1,2})\s*月?\s*(?:出\s*生|出 生)", text)
    if m:
        today = date.today()
        y, mo = int(m.group(1)), int(m.group(2))
        return today.year - y - ((today.month, today.day) < (mo, 1))

    # 3) 「23岁」/「23 周岁」（排除「23岁以下」这类）
    m = re.search(r"(?<!以下)(?<!\d)(\d{2})\s*(?:周\s*岁|岁)", text)
    if m:
        v = int(m.group(1))
        if 16 <= v <= 70:
            return v

    # 4) 紧凑写法：「女，28」/「男/30」——性别后紧跟数字
    m = re.search(r"(?:男|女)\s*[,，/｜|]\s*(\d{2})\b", text)
    if m:
        v = int(m.group(1))
        if 16 <= v <= 70:
            return v
    return None


def extract_phone(text: str) -> str:
    """电话：11 位手机号，容忍 +86 前缀、空格与横线分隔。

    **不要**用「先删掉所有 86」的做法——手机号本身可能含 ``86``
    （如 ``13800138000``），那样会把号码截断成 9 位而漏抽。
    正确做法是把 ``+86`` 作为**可选前缀**写进正则。
    """
    # 先把「138-0013-8000」「138 0013 8000」这类分隔写法压平
    compact = re.sub(r"(?<=\d)[\s\-]+(?=\d)", "", text)
    m = re.search(r"(?<!\d)(?:\+?86[\s\-]?)?(1[3-9]\d{9})(?!\d)", compact)
    if m:
        return m.group(1)
    # 兜底：原文直接找
    m = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", text)
    return m.group(1) if m else ""


def extract_email(text: str) -> str:
    """邮箱。"""
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    return m.group(0) if m else ""


def extract_education(text: str) -> str:
    """学历抽取，返回**系统枚举码**（doctor/master/bachelor/college/high_school）。

    兼容「学历：本科」这类带标签写法，也兼容无标签时按最高学历取词的写法。
    返回值务必是枚举码，因为会直接落到 ``Employee.education``。
    """
    m = re.search(r"(?:学\s*历|学\s*位|最高学历)\s*[:：]?\s*(博士研究生|硕士研究生|博士|硕士|研究生|本科|学士|大学|大专|专科|高职|高中|中专)", text)
    if m:
        return normalize_education(m.group(1))
    # 无标签时取文中**最早出现**的学历词（简历通常把最高学历写在最前）
    order = ["博士", "硕士", "研究生", "本科", "学士", "大专", "专科", "高中", "中专"]
    found = [(text.index(w), w) for w in order if w in text]
    if found:
        found.sort()
        return normalize_education(found[0][1])
    return ""


#: 中文/英文写法 → 系统学历枚举（与 ``models.mixins.Education`` 严格对齐）
EDU_CN_TO_CODE = {
    "博士": "doctor",
    "博士研究生": "doctor",
    "phd": "doctor",
    "ph.d": "doctor",
    "硕士": "master",
    "硕士研究生": "master",
    "研究生": "master",
    "mba": "master",
    "学士": "bachelor",
    "本科": "bachelor",
    "大学": "bachelor",
    "bachelor": "bachelor",
    "大专": "college",
    "专科": "college",
    "高职": "college",
    "college": "college",
    "高中": "high_school",
    "中专": "high_school",
    "中职": "high_school",
    "技校": "high_school",
    "high_school": "high_school",
    "其他": "other",
    "other": "other",
}

#: 系统学历枚举全集
EDU_CODES = ("doctor", "master", "bachelor", "college", "high_school", "other")

#: 学历 → 中文展示名（后端摘要、日志用；前端另有自己的映射表）
EDU_CODE_TO_CN = {
    "doctor": "博士",
    "master": "硕士",
    "bachelor": "本科",
    "college": "大专",
    "high_school": "高中及以下",
    "other": "其他",
}


def normalize_education(value: Any) -> str:
    """把任意写法的学历归一化为**系统枚举码**。

    简历文本、LLM 输出、旧数据里学历可能是「本科」「研究生」「Bachelor」
    等多种写法，而 ORM ``Employee.education`` 只接受
    ``doctor/master/bachelor/college/high_school/other``。
    统一在此收口，避免脏值直接写库。

    无法识别时返回空串（由调用方决定默认值），**不猜**。
    """
    if value is None:
        return ""
    raw = str(value).strip()
    if not raw:
        return ""
    if raw in EDU_CODES:
        return raw
    key = raw.lower().replace(" ", "")
    if key in EDU_CN_TO_CODE:
        return EDU_CN_TO_CODE[key]
    # 兜底：包含关系（如「本科毕业」「硕士研究生学历」）
    for cn in ("博士", "硕士", "研究生", "本科", "学士", "大专", "专科", "高中", "中专"):
        if cn in raw:
            return EDU_CN_TO_CODE[cn]
    return ""


def extract_school(text: str) -> str:
    """院校：毕业院校：X / 「X大学」/ 「X学院」/ 就读于 X。

    排除「学校」这种泛词，也排除「大学」单独成词的情况。
    """
    m = re.search(r"(?:院\s*校|毕业院校|学\s*校|就读院校|毕\s*业\s*于)\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z]{2,20})", text)
    if m:
        name = m.group(1).strip()
        if name not in ("学校", "大学", "学院"):
            return name
    # 「XX大学」「XX学院」（取第一个，且前面至少 2 个汉字）
    m = re.search(r"([\u4e00-\u9fa5]{2,12}(?:大学|学院|职业技术学院|职业学校))", text)
    if m:
        cand = m.group(1)
        # 去掉被误吞的前缀（如「教育背景华中科技大学」）
        for prefix in ("教育背景", "教育经历", "毕业院校", "就读于", "毕业于", "本科", "硕士", "博士"):
            if cand.startswith(prefix) and len(cand) > len(prefix) + 2:
                cand = cand[len(prefix):]
                break
        return cand
    return ""


#: 明显不是专业名的通用词（整串精确匹配）
_MAJOR_DENY_EXACT = {
    "知识", "技能", "背景", "课程", "成绩", "能力", "证书", "项目经验",
    "技能培训", "相关的工作", "打造专业", "专业", "方向", "相关专业",
}

#: 含这些**动词/口语片段**的一定不是专业名（专业名不会出现这些词）
_MAJOR_DENY_SUBSTR = (
    "具有", "具备", "负责", "参与", "完成", "熟悉", "熟练", "掌握", "精通",
    "了解", "阐述", "提案", "论文", "排名", "离职", "期望", "薪资", "岗位",
    "要求", "培训", "技能", "知识", "证书", "课程", "背景", "经验", "项目",
    "个人", "工作", "任职", "实习", "获奖", "自我", "评价",
    "能力", "较强", "良好", "优秀", "扎实", "英语", "数学", "沟通",
    "涉猎", "皆", "有所", "方面", "领域知识",
)


def _plausible_major(cand: str) -> bool:
    """判断一个候选串是否可能是**专业名**（宁可不抽，不要抽错）。"""
    c = (cand or "").strip(" 　·|｜,，/、-—–:：()（）")
    if not (2 <= len(c) <= 14):
        return False
    if c in _MAJOR_DENY_EXACT:
        return False
    # 「专业知识」「打造专业团队」这类句子里的「专业」不是专业名。
    # 真正带这个字的专业会以「专业」结尾，例如「计算机专业」。
    if "专业" in c and not c.endswith("专业"):
        return False
    if any(w in c for w in _MAJOR_DENY_SUBSTR):
        return False
    if re.search(r"\d", c):
        return False
    if re.fullmatch(r"[一本二三四五六七八九十]+", c):
        return False
    # 院校名不是专业
    if any(w in c for w in ("大学", "学院", "学校", "中学", "小学")):
        return False
    return True


def extract_major(text: str) -> str:
    """专业：「专业：X」/ 教育经历行「院校 + 专业 + 学历」/「XX专业」。

    真实简历的专业几乎都在**教育经历行**里，写法五花八门：
    ``广东金融学院 ｜ 软件工程 ｜ 全日制本科``、``本科：2017-2021年/汕头大学/机械设计制造及其自动化/本科``、
    ``贵州师范学院·计算机科学与技术 本科``。因此按「定界符切 token、
    学历词前一个 token 即专业」来定位，比宽泛的「XX专业」正则可靠得多
    （后者会把「专业知识」「打造专业」误当专业名）。
    """
    # 1) 显式标签：专业：软件工程（截到分隔符为止，避免吞掉后文）
    m = re.search(
        r"(?:专\s*业|主修专业|所学专业)\s*[:：]\s*([^\s，,。；;、|｜/·]{2,14})", text
    )
    if m:
        cand = re.sub(r"[（(][^）)]*[）)]", "", m.group(1)).strip()
        cand = re.sub(r"专业$", "", cand).strip()
        if _plausible_major(cand):
            return cand

    # 2) 教育经历行：按定界符切 token，取「学历词」前一个像专业的 token
    degree_re = re.compile(r"^(?:全日制|统招|在读)?(?:博士研究生|硕士研究生|研究生|博士|硕士|学士|本科|大专|专科|高职|中专|高中)")
    # 括号**不当分隔符**：「软件工程(数据分析方向)」要保持为一个 token 再剥括号
    seps = re.compile(r"[\s|｜/·,，;；\-–—]+")
    # 获奖/竞赛行的「本科生」也是学历词，否则会把「高教主赛道」当专业
    award_re = re.compile(r"大赛|比赛|竞赛|奖学金|优秀奖|获奖|荣誉|表彰|证书")
    for line in text.split("\n"):
        s = line.strip()
        if not s or len(s) > 120:
            continue
        if not re.search(r"大学|学院|学校", s):
            continue
        if award_re.search(s):
            continue
        tokens = [t.strip() for t in seps.split(s) if t.strip()]
        if len(tokens) < 2:
            continue
        for i, tok in enumerate(tokens):
            if not degree_re.match(tok):
                continue
            # 专业可能紧挨在学历词前（院校｜软件工程｜本科），也可能在后面
            # （华南农业大学 本科 环境艺术设计）。两侧各看两个 token，
            # 跳过日期、院校、学历词本身，取第一个像专业名的。
            neighbours: List[str] = []
            for step in (1, 2):
                if i - step >= 0:
                    neighbours.append(tokens[i - step])
                if i + step < len(tokens):
                    neighbours.append(tokens[i + step])
            for cand in neighbours:
                if re.search(r"\d", cand) or degree_re.match(cand):
                    continue
                # 去掉括号补充说明与「专业」后缀：「城乡规划（五年）」「测控技术与仪器专业」
                cand_clean = re.sub(r"[（(][^）)]*[）)]", "", cand).strip()
                cand_clean = re.sub(r"专业$", "", cand_clean).strip()
                if _plausible_major(cand_clean):
                    return cand_clean

    # 注意：**不做**「XX专业」式的全文兜底匹配。
    # 在自由正文里「通过专业系统学习」「发表专业论文」「打造专业团队」都会命中，
    # 抽出来的是「通过」「发表」「打造」这类垃圾值，比留空更糟。
    # 专业的可信来源只有两个：显式标签、教育经历行。
    return ""


def extract_work_years(text: str) -> Any:
    """工作年限（年）。

    两条路径，**显式声明优先**：

    1. 文本里明说：「8年工作经验」「工作年限：8年」「应届」→ 直接取；
    2. 没有明说 → 从**工作经历的时间区间**推算：取最早一段的起始年
       到「至今/最新一段结束年」的跨度。

    必须排除教育经历区间（2016-2020）与出生年份，否则会把上学年限算成工龄。
    """
    if re.search(r"应届|在校生|即将毕业", text):
        return 0.0

    # ---- 1. 显式声明 ----
    patterns = [
        r"(\d{1,2})\s*年.*(?:工作|从业|相关|研发|开发).*经\s*验",
        r"(?:工作年限|从业年限|工作经验)\s*[:：]?\s*(\d{1,2})\s*年",
        r"(\d{1,2})\s*年.*经\s*验",
        r"经\s*验\s*(\d{1,2})\s*年",
        r"(\d{1,2})\s*年(?:以上)?(?:的)?(?:工作|从业)",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            v = float(m.group(1))
            if 0 <= v <= 50:
                return v

    # ---- 2. 从工作经历时间区间推算 ----
    from datetime import date

    cur_year = date.today().year
    # 匹配 2016-2020 / 2016.09-2020.06 / 2016年9月—2020年6月 / 2020-至今
    rng_re = re.compile(
        r"(?<!\d)((?:19|20)\d{2})\s*[.年/\-]?\s*\d{0,2}\s*月?\s*"
        r"(?:[-—~至到]+)\s*"
        r"((?:19|20)\d{2}|至今|今|现在|present|Present|NOW|now)"
    )
    edu_ctx = re.compile(r"大学|学院|学校|职业技术|毕业|就读|在校|主修|学历")
    # 行首的教育类小标题（「教育背景」「教育经历」）才判定为教育段
    edu_head = re.compile(r"^\s*(?:教育背景|教育经历|学习经历|教育信息|培训经历|主修课程)")
    work_ranges: List[Tuple[int, int]] = []
    for m in rng_re.finditer(text):
        start = int(m.group(1))
        end_raw = m.group(2)
        end = cur_year if not end_raw.isdigit() else int(end_raw)
        if not (1950 <= start <= cur_year and 1950 <= end <= cur_year):
            continue
        # 取该区间所在行，判断是否属于教育经历
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        line = text[line_start : line_end if line_end != -1 else len(text)]
        # 注意：不能因为行里出现「教育」两个字就判定为学历
        # （公司名常含「教育」，如「星星教育科技」）。
        if edu_head.search(line) or edu_ctx.search(line):
            continue
        if end < start:
            continue
        work_ranges.append((start, end))

    if work_ranges:
        earliest = min(s for s, _ in work_ranges)
        latest = max(e for _, e in work_ranges)
        span = latest - earliest
        if 0 <= span <= 50:
            return float(span)
    return None


def extract_all(text: str) -> Dict[str, Any]:
    """一次性抽取全部字段（简历解析入口）。

    策略：**专用正则优先，竖线基本信息行兜底**。
    招聘平台导出的简历（BOSS/猎聘等）把性别/年龄/工龄/学历压在一行里
    用竖线分隔，专用正则容易互相误伤，因此单独解析该行，缺失字段再回填。
    """
    fields: Dict[str, Any] = {
        "name": extract_name(text),
        "gender": extract_gender(text),
        "age": extract_age(text),
        "phone": extract_phone(text),
        "email": extract_email(text),
        "education": extract_education(text),
        "school": extract_school(text),
        "major": extract_major(text),
        "work_years": extract_work_years(text),
    }

    # 竖线基本信息行兜底（只在字段缺失时回填，不覆盖已抽到的结果）
    pipe = _pipe_basic_info(text)
    from datetime import date

    if not fields["gender"] and pipe.get("gender"):
        fields["gender"] = "male" if pipe["gender"] == "男" else "female"
    if fields["age"] is None and pipe.get("age"):
        try:
            v = int(pipe["age"])
            if 16 <= v <= 70:
                fields["age"] = v
        except ValueError:
            pass
    if fields["work_years"] is None and pipe.get("work_years"):
        try:
            v = float(pipe["work_years"])
            if 0 <= v <= 50:
                fields["work_years"] = v
        except ValueError:
            pass
    if not fields["education"] and pipe.get("education"):
        fields["education"] = normalize_education(pipe["education"])
    if fields["age"] is None and pipe.get("birth"):
        # 2003年9月 → 按出生年月推年龄
        m = re.search(r"((?:19|20)\d{2})\s*[年./\-]\s*(\d{1,2})", pipe["birth"])
        if m:
            today = date.today()
            y, mo = int(m.group(1)), int(m.group(2))
            age = today.year - y - ((today.month, today.day) < (mo, 1))
            if 16 <= age <= 70:
                fields["age"] = age

    return fields


def extract_skills(text: str, dictionary: Dict[str, List[str]]) -> Tuple[List[str], Dict[str, float]]:
    """技能识别：按技能词典匹配，返回技能列表与熟练度。

    熟练度按出现次数估算（1-5 分），并额外从证书/等级描述里取词。
    """
    skills: List[str] = []
    levels: Dict[str, float] = {}
    lower = text.lower()

    for _category, words in dictionary.items():
        for w in words:
            if w.lower() in lower:
                if w not in skills:
                    skills.append(w)
                    cnt = len(re.findall(re.escape(w), text, flags=re.IGNORECASE))
                    levels[w] = round(min(5.0, 1.0 + cnt * 0.6), 1)
    return skills, levels


__all__ = [
    "clean_resume_text",
    "extract_all",
    "extract_name",
    "extract_gender",
    "extract_age",
    "extract_phone",
    "extract_email",
    "extract_education",
    "extract_school",
    "extract_major",
    "extract_work_years",
    "extract_skills",
    "is_likely_name",
    "normalize_education",
    "EDU_CN_TO_CODE",
    "EDU_CODE_TO_CN",
    "EDU_CODES",
]