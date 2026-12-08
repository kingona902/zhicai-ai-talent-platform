# -*- coding: utf-8 -*-
"""种子数据定义（部门 / 岗位 / 人才 / 课程 / 题库 / 标签 / 技能 / Prompt / 模型等）。

本模块只存放**纯数据**，不含任何数据库操作，便于被 :mod:`app.db.seed` 引用、
也便于其他队友（前端 mock、测试用例）直接复用。
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 部门（8 个 + 公司根节点）
# ---------------------------------------------------------------------------
DEPARTMENTS: list[dict] = [
    {"code": "COMPANY", "name": "华智科技集团有限公司", "short_name": "华智集团", "dept_type": "company", "level": 1,
     "location": "北京", "cost_center": "CC000", "description": "集团总部，统筹战略、经营与人才管理。"},
    {"code": "D001", "name": "党委组织部", "short_name": "组织部", "dept_type": "department", "level": 2,
     "location": "北京", "cost_center": "CC101", "headcount": 12,
     "description": "负责党的建设、干部选拔任用、人才政策制定与人才发展统筹。"},
    {"code": "D002", "name": "人力资源部", "short_name": "人资部", "dept_type": "department", "level": 2,
     "location": "北京", "cost_center": "CC102", "headcount": 26,
     "description": "负责招聘配置、绩效薪酬、培训发展、员工关系与人力资源数字化建设。"},
    {"code": "D003", "name": "数字化转型部", "short_name": "数字化部", "dept_type": "department", "level": 2,
     "location": "北京", "cost_center": "CC103", "headcount": 34,
     "description": "负责数字化转型规划、数据治理、应用架构与 AI 智能应用落地。"},
    {"code": "D004", "name": "研发中心", "short_name": "研发中心", "dept_type": "center", "level": 2,
     "location": "北京", "cost_center": "CC104", "headcount": 86,
     "description": "负责核心产品研发、算法研究、平台架构与技术中台建设。"},
    {"code": "D005", "name": "市场营销部", "short_name": "市场部", "dept_type": "department", "level": 2,
     "location": "上海", "cost_center": "CC105", "headcount": 32,
     "description": "负责品牌建设、市场推广、客户拓展与销售支持。"},
    {"code": "D006", "name": "财务管理部", "short_name": "财务部", "dept_type": "department", "level": 2,
     "location": "北京", "cost_center": "CC106", "headcount": 24,
     "description": "负责预算管理、资金管理、财务核算、经营分析与税务合规。"},
    {"code": "D007", "name": "生产运营部", "short_name": "运营部", "dept_type": "department", "level": 2,
     "location": "天津", "cost_center": "CC107", "headcount": 58,
     "description": "负责生产计划、现场管理、质量控制、安全生产与交付保障。"},
    {"code": "D008", "name": "法务合规部", "short_name": "法务部", "dept_type": "department", "level": 2,
     "location": "北京", "cost_center": "CC108", "headcount": 14,
     "description": "负责合同管理、法律事务、数据合规、内控与风险管理。"},
]


# ---------------------------------------------------------------------------
# 岗位（22 个）
# ---------------------------------------------------------------------------
POSITIONS: list[dict] = [
    # 党委组织部
    {"code": "P001", "name": "党委组织部部长", "dept": "D001", "job_family": "hr", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "bachelor", "experience_min": 8,
     "salary_range": "45-65K·16薪", "is_key_position": True,
     "responsibility": "统筹党的建设、干部管理、人才政策与组织建设。",
     "requirement": "中共党员，本科及以上，8 年以上组织人事工作经验。",
     "required_skills": ["干部管理", "组织建设", "人才政策", "党建"],
     "competency_model": {"management": 0.3, "professional": 0.3, "communication": 0.2, "execution": 0.2}},
    {"code": "P002", "name": "组织发展专员", "dept": "D001", "job_family": "hr", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 2, "education_min": "bachelor", "experience_min": 3,
     "salary_range": "15-26K·15薪", "is_key_position": False,
     "responsibility": "负责组织诊断、干部考察、人才盘点与梯队建设。",
     "requirement": "本科及以上，3 年以上组织发展或人才管理经验。",
     "required_skills": ["人才盘点", "组织诊断", "干部考察", "九宫格"],
     "competency_model": {"professional": 0.35, "communication": 0.25, "execution": 0.2, "learning": 0.2}},
    # 人力资源部
    {"code": "P003", "name": "人力资源部部长", "dept": "D002", "job_family": "hr", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "bachelor", "experience_min": 8,
     "salary_range": "45-65K·16薪", "is_key_position": True,
     "responsibility": "统筹人力资源规划、招聘、绩效、薪酬、培训与员工关系。",
     "requirement": "本科及以上，8 年以上人力资源全模块经验。",
     "required_skills": ["人力资源规划", "绩效管理", "薪酬体系", "组织发展"],
     "competency_model": {"management": 0.3, "professional": 0.3, "communication": 0.2, "execution": 0.2}},
    {"code": "P004", "name": "HRBP", "dept": "D002", "job_family": "hr", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 4, "education_min": "bachelor", "experience_min": 5,
     "salary_range": "20-32K·15薪", "is_key_position": False,
     "responsibility": "作为业务伙伴提供人才、组织与绩效解决方案。",
     "requirement": "本科及以上，5 年以上 HR 经验，2 年以上 HRBP 经验。",
     "required_skills": ["人才盘点", "组织发展", "绩效管理", "员工关系", "招聘"],
     "competency_model": {"professional": 0.25, "communication": 0.25, "management": 0.2, "execution": 0.15, "learning": 0.15}},
    {"code": "P005", "name": "招聘专家", "dept": "D002", "job_family": "hr", "job_category": "professional",
     "level_min": "P5", "level_max": "P6", "headcount": 3, "education_min": "bachelor", "experience_min": 3,
     "salary_range": "15-24K·15薪", "is_key_position": False,
     "responsibility": "负责关键岗位招聘交付、人才寻访与雇主品牌运营。",
     "requirement": "本科及以上，3 年以上招聘经验。",
     "required_skills": ["技术招聘", "人才寻访", "面试评估", "渠道管理"],
     "competency_model": {"professional": 0.3, "communication": 0.25, "execution": 0.2, "learning": 0.15, "innovation": 0.1}},
    {"code": "P006", "name": "培训发展专员", "dept": "D002", "job_family": "hr", "job_category": "professional",
     "level_min": "P4", "level_max": "P6", "headcount": 3, "education_min": "bachelor", "experience_min": 2,
     "salary_range": "12-20K·14薪", "is_key_position": False,
     "responsibility": "负责培训项目策划、课程运营与学习平台管理。",
     "requirement": "本科及以上，2 年以上培训或课程运营经验。",
     "required_skills": ["培训项目", "课程开发", "学习运营", "讲师管理"],
     "competency_model": {"professional": 0.3, "communication": 0.3, "execution": 0.25, "innovation": 0.15}},
    {"code": "P007", "name": "薪酬绩效专员", "dept": "D002", "job_family": "hr", "job_category": "professional",
     "level_min": "P5", "level_max": "P6", "headcount": 2, "education_min": "bachelor", "experience_min": 3,
     "salary_range": "15-24K·15薪", "is_key_position": False,
     "responsibility": "负责薪酬核算、市场对标、绩效方案设计与落地。",
     "requirement": "本科及以上，3 年以上薪酬绩效经验。",
     "required_skills": ["薪酬核算", "薪酬对标", "绩效方案", "Excel"],
     "competency_model": {"professional": 0.4, "execution": 0.25, "learning": 0.2, "communication": 0.15}},
    # 数字化转型部
    {"code": "P008", "name": "数字化转型总监", "dept": "D003", "job_family": "tech", "job_category": "management",
     "level_min": "M3", "level_max": "M3", "headcount": 1, "education_min": "master", "experience_min": 10,
     "salary_range": "60-90K·16薪", "is_key_position": True,
     "responsibility": "统筹数字化转型战略规划、架构治理与 AI 应用落地。",
     "requirement": "硕士及以上，10 年以上数字化经验，5 年以上管理经验。",
     "required_skills": ["数字化转型", "企业架构", "数据治理", "组织变革", "项目管理"],
     "competency_model": {"professional": 0.3, "management": 0.3, "innovation": 0.2, "communication": 0.1, "execution": 0.1}},
    {"code": "P009", "name": "数据治理专家", "dept": "D003", "job_family": "tech", "job_category": "technical",
     "level_min": "P6", "level_max": "P8", "headcount": 3, "education_min": "bachelor", "experience_min": 5,
     "salary_range": "25-40K·15薪", "is_key_position": False,
     "responsibility": "负责数据标准、主数据、元数据与数据质量管理。",
     "requirement": "本科及以上，5 年以上数据治理经验。",
     "required_skills": ["数据治理", "数据标准", "主数据", "元数据", "数据质量"],
     "competency_model": {"professional": 0.4, "execution": 0.25, "learning": 0.2, "communication": 0.15}},
    {"code": "P010", "name": "数据仓库工程师", "dept": "D003", "job_family": "tech", "job_category": "technical",
     "level_min": "P5", "level_max": "P7", "headcount": 4, "education_min": "bachelor", "experience_min": 4,
     "salary_range": "28-42K·15薪", "is_key_position": False,
     "responsibility": "负责分析数据仓库建模、ETL 开发与指标体系落地。",
     "requirement": "本科及以上，4 年以上数仓开发经验。",
     "required_skills": ["SQL", "数据建模", "ETL", "PostgreSQL", "维度建模"],
     "competency_model": {"professional": 0.35, "skill": 0.3, "execution": 0.15, "learning": 0.1, "communication": 0.1}},
    {"code": "P011", "name": "产品经理", "dept": "D003", "job_family": "product", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 4, "education_min": "bachelor", "experience_min": 4,
     "salary_range": "25-38K·15薪", "is_key_position": False,
     "responsibility": "负责人力资源数字化产品的规划、设计与迭代。",
     "requirement": "本科及以上，4 年以上 B 端产品经验。",
     "required_skills": ["产品设计", "需求分析", "B 端产品", "原型设计", "数据分析"],
     "competency_model": {"professional": 0.3, "innovation": 0.2, "communication": 0.2, "execution": 0.2, "learning": 0.1}},
    # 研发中心
    {"code": "P012", "name": "研发中心总经理", "dept": "D004", "job_family": "tech", "job_category": "management",
     "level_min": "M3", "level_max": "M3", "headcount": 1, "education_min": "master", "experience_min": 12,
     "salary_range": "70-100K·16薪", "is_key_position": True,
     "responsibility": "统筹产品研发、技术架构、算法研究与技术团队建设。",
     "requirement": "硕士及以上，12 年以上研发经验，5 年以上团队管理经验。",
     "required_skills": ["技术架构", "研发管理", "团队建设", "技术战略"],
     "competency_model": {"management": 0.35, "professional": 0.3, "communication": 0.15, "innovation": 0.2}},
    {"code": "P013", "name": "AI 算法工程师", "dept": "D004", "job_family": "tech", "job_category": "technical",
     "level_min": "P5", "level_max": "P8", "headcount": 8, "education_min": "master", "experience_min": 3,
     "salary_range": "35-55K·15薪", "is_key_position": True,
     "responsibility": "负责大模型应用算法、RAG 检索与智能体工作流研发。",
     "requirement": "硕士及以上，3 年以上算法工程经验。",
     "required_skills": ["Python", "PyTorch", "大模型微调", "RAG", "向量检索", "Prompt 工程"],
     "competency_model": {"professional": 0.35, "skill": 0.3, "innovation": 0.15, "learning": 0.1, "execution": 0.1}},
    {"code": "P014", "name": "高级后端开发工程师", "dept": "D004", "job_family": "tech", "job_category": "technical",
     "level_min": "P5", "level_max": "P8", "headcount": 10, "education_min": "bachelor", "experience_min": 5,
     "salary_range": "30-45K·15薪", "is_key_position": False,
     "responsibility": "负责平台后端服务设计、开发与性能优化。",
     "requirement": "本科及以上，5 年以上后端开发经验。",
     "required_skills": ["Python", "FastAPI", "SQLAlchemy", "MySQL", "Redis", "微服务"],
     "competency_model": {"professional": 0.35, "skill": 0.3, "execution": 0.15, "communication": 0.1, "learning": 0.1}},
    {"code": "P015", "name": "前端开发工程师", "dept": "D004", "job_family": "tech", "job_category": "technical",
     "level_min": "P4", "level_max": "P7", "headcount": 8, "education_min": "bachelor", "experience_min": 3,
     "salary_range": "18-28K·15薪", "is_key_position": False,
     "responsibility": "负责平台 Web 与移动端前端开发与可视化实现。",
     "requirement": "本科及以上，3 年以上前端开发经验。",
     "required_skills": ["TypeScript", "React", "ECharts", "CSS", "状态管理"],
     "competency_model": {"professional": 0.3, "skill": 0.3, "execution": 0.2, "communication": 0.1, "learning": 0.1}},
    {"code": "P016", "name": "测试开发工程师", "dept": "D004", "job_family": "tech", "job_category": "technical",
     "level_min": "P4", "level_max": "P7", "headcount": 6, "education_min": "bachelor", "experience_min": 3,
     "salary_range": "16-26K·14薪", "is_key_position": False,
     "responsibility": "负责自动化测试体系建设、性能测试与质量保障。",
     "requirement": "本科及以上，3 年以上测试开发经验。",
     "required_skills": ["自动化测试", "Python", "性能测试", "接口测试", "CI/CD"],
     "competency_model": {"professional": 0.35, "skill": 0.3, "execution": 0.2, "learning": 0.15}},
    {"code": "P017", "name": "架构师", "dept": "D004", "job_family": "tech", "job_category": "technical",
     "level_min": "P7", "level_max": "P9", "headcount": 3, "education_min": "master", "experience_min": 8,
     "salary_range": "45-70K·16薪", "is_key_position": True,
     "responsibility": "负责系统架构设计、技术选型与技术难题攻关。",
     "requirement": "硕士及以上，8 年以上研发经验。",
     "required_skills": ["系统架构", "微服务", "高并发", "分布式", "技术选型"],
     "competency_model": {"professional": 0.4, "skill": 0.3, "innovation": 0.15, "communication": 0.1, "execution": 0.05}},
    # 市场营销部
    {"code": "P018", "name": "市场营销部部长", "dept": "D005", "job_family": "market", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "bachelor", "experience_min": 8,
     "salary_range": "40-60K·16薪", "is_key_position": True,
     "responsibility": "统筹品牌建设、市场推广与客户拓展。",
     "requirement": "本科及以上，8 年以上市场管理经验。",
     "required_skills": ["市场战略", "品牌管理", "渠道拓展", "团队管理"],
     "competency_model": {"management": 0.3, "professional": 0.3, "communication": 0.2, "innovation": 0.2}},
    {"code": "P019", "name": "品牌市场经理", "dept": "D005", "job_family": "market", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 2, "education_min": "bachelor", "experience_min": 5,
     "salary_range": "22-35K·15薪", "is_key_position": False,
     "responsibility": "负责品牌定位、内容营销与市场活动策划。",
     "requirement": "本科及以上，5 年以上品牌或市场经验。",
     "required_skills": ["品牌策划", "内容营销", "活动运营", "新媒体", "市场调研"],
     "competency_model": {"professional": 0.3, "innovation": 0.25, "communication": 0.2, "execution": 0.15, "learning": 0.1}},
    {"code": "P020", "name": "客户成功经理", "dept": "D005", "job_family": "market", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 4, "education_min": "bachelor", "experience_min": 4,
     "salary_range": "18-30K·15薪", "is_key_position": False,
     "responsibility": "负责客户关系维护、需求对接与续约增购。",
     "requirement": "本科及以上，4 年以上客户成功或销售经验。",
     "required_skills": ["客户管理", "需求对接", "商务谈判", "解决方案"],
     "competency_model": {"professional": 0.25, "communication": 0.3, "execution": 0.25, "professional_2": 0.0, "learning": 0.2}},
    # 财务管理部
    {"code": "P021", "name": "财务管理部部长", "dept": "D006", "job_family": "finance", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "bachelor", "experience_min": 10,
     "salary_range": "50-70K·16薪", "is_key_position": True,
     "responsibility": "统筹预算、资金、核算、税务与财务分析。",
     "requirement": "本科及以上，10 年以上财务管理经验，持 CPA 优先。",
     "required_skills": ["财务管理", "预算管理", "资金管理", "税务筹划"],
     "competency_model": {"management": 0.3, "professional": 0.4, "execution": 0.2, "communication": 0.1}},
    {"code": "P022", "name": "财务分析师", "dept": "D006", "job_family": "finance", "job_category": "professional",
     "level_min": "P5", "level_max": "P7", "headcount": 4, "education_min": "bachelor", "experience_min": 4,
     "salary_range": "20-32K·15薪", "is_key_position": False,
     "responsibility": "负责经营分析、预算编制与投资测算。",
     "requirement": "本科及以上，4 年以上财务分析经验。",
     "required_skills": ["财务分析", "预算管理", "Excel", "SQL", "经营分析"],
     "competency_model": {"professional": 0.35, "skill": 0.25, "execution": 0.2, "communication": 0.1, "learning": 0.1}},
    # 生产运营部
    {"code": "P023", "name": "生产运营部部长", "dept": "D007", "job_family": "ops", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "bachelor", "experience_min": 8,
     "salary_range": "35-55K·16薪", "is_key_position": True,
     "responsibility": "统筹生产计划、现场管理、质量与安全管理。",
     "requirement": "本科及以上，8 年以上生产运营经验。",
     "required_skills": ["生产管理", "精益生产", "质量管理", "安全管理"],
     "competency_model": {"management": 0.3, "professional": 0.3, "execution": 0.3, "communication": 0.1}},
    {"code": "P024", "name": "生产运营主管", "dept": "D007", "job_family": "ops", "job_category": "management",
     "level_min": "M1", "level_max": "M1", "headcount": 4, "education_min": "bachelor", "experience_min": 5,
     "salary_range": "18-28K·15薪", "is_key_position": False,
     "responsibility": "负责班组生产管理、精益改善与安全管理。",
     "requirement": "本科及以上，5 年以上生产管理经验。",
     "required_skills": ["生产管理", "精益生产", "质量管理", "安全管理", "团队管理"],
     "competency_model": {"professional": 0.25, "management": 0.3, "execution": 0.25, "communication": 0.1, "innovation": 0.1}},
    # 法务合规部
    {"code": "P025", "name": "法务合规部部长", "dept": "D008", "job_family": "legal", "job_category": "management",
     "level_min": "M2", "level_max": "M3", "headcount": 1, "education_min": "master", "experience_min": 8,
     "salary_range": "40-60K·16薪", "is_key_position": True,
     "responsibility": "统筹法律事务、合规管理与风险控制。",
     "requirement": "硕士及以上，8 年以上法务经验，持法律职业资格。",
     "required_skills": ["法律事务", "合规管理", "风险控制", "合同管理"],
     "competency_model": {"professional": 0.4, "management": 0.25, "communication": 0.2, "execution": 0.15}},
    {"code": "P026", "name": "法务合规专员", "dept": "D008", "job_family": "legal", "job_category": "professional",
     "level_min": "P4", "level_max": "P7", "headcount": 3, "education_min": "master", "experience_min": 3,
     "salary_range": "18-30K·15薪", "is_key_position": False,
     "responsibility": "负责合同审核、数据合规评估与争议处理。",
     "requirement": "硕士及以上，3 年以上法务经验。",
     "required_skills": ["合同法", "数据合规", "个人信息保护", "法律文书", "风险识别"],
     "competency_model": {"professional": 0.35, "communication": 0.2, "execution": 0.2, "learning": 0.15, "innovation": 0.1}},
]


# ---------------------------------------------------------------------------
# 人才标签体系（技能/能力/特质/职业倾向）
# ---------------------------------------------------------------------------
TALENT_TAGS: list[dict] = [
    # 专业技能（skill）
    {"code": "SK001", "name": "Python", "category": "skill", "color": "#1677ff"},
    {"code": "SK002", "name": "Java", "category": "skill", "color": "#1677ff"},
    {"code": "SK003", "name": "TypeScript", "category": "skill", "color": "#1677ff"},
    {"code": "SK004", "name": "SQL", "category": "skill", "color": "#1677ff"},
    {"code": "SK005", "name": "PyTorch", "category": "skill", "color": "#1677ff"},
    {"code": "SK006", "name": "大模型微调", "category": "skill", "color": "#1677ff"},
    {"code": "SK007", "name": "RAG 检索增强", "category": "skill", "color": "#1677ff"},
    {"code": "SK008", "name": "数据治理", "category": "skill", "color": "#13c2c2"},
    {"code": "SK009", "name": "数据建模", "category": "skill", "color": "#13c2c2"},
    {"code": "SK010", "name": "微服务架构", "category": "skill", "color": "#1677ff"},
    {"code": "SK011", "name": "企业架构", "category": "skill", "color": "#13c2c2"},
    {"code": "SK012", "name": "精益生产", "category": "skill", "color": "#fa8c16"},
    {"code": "SK013", "name": "质量管理", "category": "skill", "color": "#fa8c16"},
    {"code": "SK014", "name": "财务分析", "category": "skill", "color": "#722ed1"},
    {"code": "SK015", "name": "预算管理", "category": "skill", "color": "#722ed1"},
    {"code": "SK016", "name": "合同法", "category": "skill", "color": "#eb2f96"},
    {"code": "SK017", "name": "数据合规", "category": "skill", "color": "#eb2f96"},
    {"code": "SK018", "name": "人才盘点", "category": "skill", "color": "#52c41a"},
    {"code": "SK019", "name": "组织发展", "category": "skill", "color": "#52c41a"},
    {"code": "SK020", "name": "招聘管理", "category": "skill", "color": "#52c41a"},
    {"code": "SK021", "name": "绩效管理", "category": "skill", "color": "#52c41a"},
    {"code": "SK022", "name": "产品设计", "category": "skill", "color": "#faad14"},
    {"code": "SK023", "name": "数据可视化", "category": "skill", "color": "#faad14"},
    {"code": "SK024", "name": "项目管理", "category": "skill", "color": "#2f54eb"},
    {"code": "SK025", "name": "Prompt 工程", "category": "skill", "color": "#1677ff"},
    # 能力素质（competency）
    {"code": "CP001", "name": "战略思维", "category": "competency", "color": "#2f54eb"},
    {"code": "CP002", "name": "跨部门协同", "category": "competency", "color": "#2f54eb"},
    {"code": "CP003", "name": "团队管理", "category": "competency", "color": "#2f54eb"},
    {"code": "CP004", "name": "业务洞察", "category": "competency", "color": "#2f54eb"},
    {"code": "CP005", "name": "推动执行", "category": "competency", "color": "#2f54eb"},
    {"code": "CP006", "name": "创新变革", "category": "competency", "color": "#2f54eb"},
    {"code": "CP007", "name": "学习敏锐度", "category": "competency", "color": "#2f54eb"},
    {"code": "CP008", "name": "沟通影响", "category": "competency", "color": "#2f54eb"},
    {"code": "CP009", "name": "抗压能力", "category": "competency", "color": "#2f54eb"},
    {"code": "CP010", "name": "结构化思维", "category": "competency", "color": "#2f54eb"},
    # 性格特质（personality）
    {"code": "PS001", "name": "严谨细致", "category": "personality", "color": "#13c2c2"},
    {"code": "PS002", "name": "主动进取", "category": "personality", "color": "#13c2c2"},
    {"code": "PS003", "name": "沉稳可靠", "category": "personality", "color": "#13c2c2"},
    {"code": "PS004", "name": "开放包容", "category": "personality", "color": "#13c2c2"},
    # 职业倾向（career）
    {"code": "CR001", "name": "技术专家路线", "category": "career", "color": "#722ed1"},
    {"code": "CR002", "name": "管理路线", "category": "career", "color": "#722ed1"},
    {"code": "CR003", "name": "复合型人才", "category": "career", "color": "#722ed1"},
]


# ---------------------------------------------------------------------------
# 40+ 人才档案（中文姓名 / 部门 / 岗位 / 学历 / 年龄 / 职级 / 技能 / 绩效 / 潜力 / 司龄）
# ---------------------------------------------------------------------------
#: 字段：no(工号序号) name gender dept position level education school major
#:       age hire_years(司龄) work_years performance potential status
#:       skills certificates projects is_key_talent succession_ready
EMPLOYEES: list[dict] = [
    # ---------------- 党委组织部 ----------------
    {"no": 1001, "name": "陈建国", "gender": "male", "dept": "D001", "position": "P001", "level": "M3",
     "education": "master", "school": "中国人民大学", "major": "公共管理", "age": 52, "hire_years": 18.5, "work_years": 26.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["干部管理", "组织建设", "人才政策", "党建"], "projects": 12,
     "certificates": ["高级人力资源管理师"], "tags": ["战略思维", "团队管理", "沉稳可靠", "管理路线"]},
    {"no": 1002, "name": "李慧敏", "gender": "female", "dept": "D001", "position": "P002", "level": "P6",
     "education": "master", "school": "北京大学", "major": "社会学", "age": 34, "hire_years": 6.2, "work_years": 9.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["人才盘点", "组织诊断", "干部考察", "九宫格"], "projects": 8,
     "certificates": ["人才测评师"], "tags": ["人才盘点", "组织发展", "结构化思维", "主动进取", "复合型人才"]},
    # ---------------- 人力资源部 ----------------
    {"no": 1003, "name": "王秀英", "gender": "female", "dept": "D002", "position": "P003", "level": "M3",
     "education": "master", "school": "复旦大学", "major": "人力资源管理", "age": 48, "hire_years": 15.0, "work_years": 23.0,
     "performance": "S", "potential": "high", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["人力资源规划", "绩效管理", "薪酬体系", "组织发展"], "projects": 15,
     "certificates": ["高级人力资源管理师", "GCDF 生涯规划师"], "tags": ["战略思维", "团队管理", "沟通影响", "管理路线"]},
    {"no": 1004, "name": "张伟强", "gender": "male", "dept": "D002", "position": "P004", "level": "P6",
     "education": "bachelor", "school": "上海交通大学", "major": "工商管理", "age": 36, "hire_years": 7.5, "work_years": 12.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["人才盘点", "组织发展", "绩效管理", "员工关系", "招聘"], "projects": 10,
     "certificates": ["人力资源管理师二级"], "tags": ["人才盘点", "组织发展", "跨部门协同", "主动进取", "复合型人才"]},
    {"no": 1005, "name": "赵晓丹", "gender": "female", "dept": "D002", "position": "P005", "level": "P6",
     "education": "bachelor", "school": "南开大学", "major": "人力资源管理", "age": 31, "hire_years": 4.3, "work_years": 8.0,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["技术招聘", "人才寻访", "面试评估", "渠道管理"], "projects": 6,
     "certificates": [], "tags": ["招聘管理", "沟通影响", "主动进取", "技术专家路线"]},
    {"no": 1006, "name": "刘志明", "gender": "male", "dept": "D002", "position": "P005", "level": "P5",
     "education": "bachelor", "school": "武汉大学", "major": "心理学", "age": 27, "hire_years": 2.1, "work_years": 4.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["技术招聘", "面试评估", "人才寻访"], "projects": 3,
     "certificates": [], "tags": ["招聘管理", "学习敏锐度", "开放包容"]},
    {"no": 1007, "name": "孙丽华", "gender": "female", "dept": "D002", "position": "P006", "level": "P5",
     "education": "bachelor", "school": "华中科技大学", "major": "教育技术学", "age": 33, "hire_years": 5.6, "work_years": 9.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["培训项目", "课程开发", "学习运营", "讲师管理"], "projects": 9,
     "certificates": ["企业培训师"], "tags": ["沟通影响", "学习敏锐度", "开放包容", "技术专家路线"]},
    {"no": 1008, "name": "周文涛", "gender": "male", "dept": "D002", "position": "P007", "level": "P6",
     "education": "bachelor", "school": "中央财经大学", "major": "人力资源管理", "age": 35, "hire_years": 6.8, "work_years": 11.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["薪酬核算", "薪酬对标", "绩效方案", "Excel"], "projects": 7,
     "certificates": ["人力资源管理师二级"], "tags": ["绩效管理", "严谨细致", "沉稳可靠", "技术专家路线"]},
    {"no": 1009, "name": "马晓燕", "gender": "female", "dept": "D002", "position": "P006", "level": "P4",
     "education": "bachelor", "school": "中国劳动关系学院", "major": "劳动关系", "age": 25, "hire_years": 1.2, "work_years": 2.5,
     "performance": "B", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["培训项目", "学习运营", "员工关系"], "projects": 2,
     "certificates": [], "tags": ["学习敏锐度", "主动进取", "开放包容"]},
    {"no": 1010, "name": "郑晓峰", "gender": "male", "dept": "D002", "position": "P004", "level": "P7",
     "education": "master", "school": "浙江大学", "major": "应用心理学", "age": 41, "hire_years": 10.5, "work_years": 16.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["人才盘点", "组织诊断", "绩效管理", "跨部门协同"], "projects": 13,
     "certificates": ["高级人力资源管理师", "心理咨询师二级"], "tags": ["人才盘点", "组织结构化思维", "沉稳可靠", "复合型人才"]},
    # ---------------- 数字化转型部 ----------------
    {"no": 2001, "name": "黄志远", "gender": "male", "dept": "D003", "position": "P008", "level": "M3",
     "education": "master", "school": "清华大学", "major": "管理科学与工程", "age": 44, "hire_years": 8.0, "work_years": 20.0,
     "performance": "S", "potential": "high", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["数字化转型", "企业架构", "数据治理", "组织变革", "项目管理"], "projects": 18,
     "certificates": ["TOGAF 认证", "PMP"], "tags": ["战略思维", "团队管理", "创新变革", "管理路线"]},
    {"no": 2002, "name": "吴海鹏", "gender": "male", "dept": "D003", "position": "P009", "level": "P7",
     "education": "master", "school": "北京航空航天大学", "major": "计算机科学", "age": 38, "hire_years": 6.5, "work_years": 13.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["数据治理", "数据标准", "主数据", "元数据", "数据质量"], "projects": 11,
     "certificates": ["CDMP", "CDGA"], "tags": ["数据治理", "结构化思维", "主动进取", "技术专家路线"]},
    {"no": 2003, "name": "徐丹", "gender": "female", "dept": "D003", "position": "P010", "level": "P6",
     "education": "bachelor", "school": "同济大学", "major": "软件工程", "age": 30, "hire_years": 4.0, "work_years": 7.0,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["SQL", "数据建模", "ETL", "PostgreSQL", "维度建模"], "projects": 8,
     "certificates": [], "tags": ["数据建模", "严谨细致", "主动进取", "技术专家路线"]},
    {"no": 2004, "name": "胡明辉", "gender": "male", "dept": "D003", "position": "P010", "level": "P5",
     "education": "bachelor", "school": "哈尔滨工业大学", "major": "计算机科学", "age": 27, "hire_years": 2.3, "work_years": 4.5,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["SQL", "ETL", "Python", "数据建模"], "projects": 4,
     "certificates": [], "tags": ["学习敏锐度", "严谨细致", "技术专家路线"]},
    {"no": 2005, "name": "林晓芸", "gender": "female", "dept": "D003", "position": "P011", "level": "P6",
     "education": "master", "school": "中国人民大学", "major": "信息管理与信息系统", "age": 32, "hire_years": 5.2, "work_years": 8.5,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["产品设计", "需求分析", "B 端产品", "原型设计", "数据分析"], "projects": 10,
     "certificates": ["NPDP 产品经理认证"], "tags": ["产品设计", "业务洞察", "创新变革", "复合型人才"]},
    {"no": 2006, "name": "曹雪梅", "gender": "female", "dept": "D003", "position": "P011", "level": "P5",
     "education": "bachelor", "school": "南京大学", "major": "信息管理", "age": 28, "hire_years": 3.1, "work_years": 5.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["产品设计", "需求分析", "原型设计", "数据分析"], "projects": 5,
     "certificates": [], "tags": ["产品设计", "沟通影响", "学习敏锐度"]},
    {"no": 2007, "name": "谢文博", "gender": "male", "dept": "D003", "position": "P009", "level": "P6",
     "education": "master", "school": "西安电子科技大学", "major": "信息安全", "age": 33, "hire_years": 4.8, "work_years": 9.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["数据治理", "数据安全", "数据标准", "合规"], "projects": 7,
     "certificates": ["CISP"], "tags": ["数据治理", "严谨细致", "沉稳可靠", "技术专家路线"]},
    {"no": 2008, "name": "邹佳琪", "gender": "female", "dept": "D003", "position": "P011", "level": "P4",
     "education": "bachelor", "school": "北京邮电大学", "major": "电子商务", "age": 24, "hire_years": 0.8, "work_years": 1.5,
     "performance": "B", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["需求分析", "原型设计", "数据分析"], "projects": 1,
     "certificates": [], "tags": ["学习敏锐度", "主动进取", "开放包容"]},
    # ---------------- 研发中心 ----------------
    {"no": 3001, "name": "罗建华", "gender": "male", "dept": "D004", "position": "P012", "level": "M3",
     "education": "doctor", "school": "中国科学院大学", "major": "计算机科学与技术", "age": 47, "hire_years": 12.0, "work_years": 22.0,
     "performance": "S", "potential": "high", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["技术架构", "研发管理", "团队建设", "技术战略", "分布式系统"], "projects": 24,
     "certificates": ["正高级工程师"], "tags": ["战略思维", "团队管理", "创新变革", "管理路线"]},
    {"no": 3002, "name": "林俊杰", "gender": "male", "dept": "D004", "position": "P013", "level": "P7",
     "education": "doctor", "school": "清华大学", "major": "人工智能", "age": 35, "hire_years": 4.5, "work_years": 10.0,
     "performance": "S", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["Python", "PyTorch", "大模型微调", "RAG", "向量检索", "Prompt 工程"], "projects": 14,
     "certificates": [], "tags": ["大模型微调", "RAG 检索增强", "创新变革", "技术专家路线"]},
    {"no": 3003, "name": "陈思远", "gender": "male", "dept": "D004", "position": "P013", "level": "P6",
     "education": "master", "school": "上海交通大学", "major": "计算机科学", "age": 30, "hire_years": 3.2, "work_years": 7.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["Python", "PyTorch", "RAG", "向量检索", "NLP"], "projects": 9,
     "certificates": [], "tags": ["RAG 检索增强", "PyTorch", "学习敏锐度", "技术专家路线"]},
    {"no": 3004, "name": "王梓涵", "gender": "female", "dept": "D004", "position": "P013", "level": "P5",
     "education": "master", "school": "浙江大学", "major": "控制科学与工程", "age": 27, "hire_years": 1.8, "work_years": 3.5,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["Python", "PyTorch", "Prompt 工程", "机器学习"], "projects": 4,
     "certificates": [], "tags": ["PyTorch", "Prompt 工程", "学习敏锐度", "技术专家路线"]},
    {"no": 3005, "name": "刘鹏飞", "gender": "male", "dept": "D004", "position": "P017", "level": "P8",
     "education": "master", "school": "华中科技大学", "major": "计算机系统结构", "age": 40, "hire_years": 9.0, "work_years": 16.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["系统架构", "微服务", "高并发", "分布式", "技术选型"], "projects": 20,
     "certificates": ["系统架构设计师"], "tags": ["微服务架构", "结构化思维", "沉稳可靠", "技术专家路线"]},
    {"no": 3006, "name": "周凯", "gender": "male", "dept": "D004", "position": "P014", "level": "P6",
     "education": "bachelor", "school": "大连理工大学", "major": "软件工程", "age": 31, "hire_years": 5.0, "work_years": 8.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["Python", "FastAPI", "SQLAlchemy", "MySQL", "Redis", "微服务"], "projects": 12,
     "certificates": [], "tags": ["Python", "微服务架构", "严谨细致", "技术专家路线"]},
    {"no": 3007, "name": "李梦洁", "gender": "female", "dept": "D004", "position": "P014", "level": "P6",
     "education": "master", "school": "中国科学技术大学", "major": "计算机应用技术", "age": 29, "hire_years": 3.5, "work_years": 6.0,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker"], "projects": 8,
     "certificates": [], "tags": ["Python", "学习敏锐度", "主动进取", "技术专家路线"]},
    {"no": 3008, "name": "张浩宇", "gender": "male", "dept": "D004", "position": "P014", "level": "P5",
     "education": "bachelor", "school": "东北大学", "major": "计算机科学", "age": 26, "hire_years": 1.5, "work_years": 3.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["Python", "FastAPI", "MySQL", "Git"], "projects": 3,
     "certificates": [], "tags": ["Python", "学习敏锐度", "开放包容"]},
    {"no": 3009, "name": "徐婷", "gender": "female", "dept": "D004", "position": "P015", "level": "P6",
     "education": "bachelor", "school": "中国美术学院", "major": "数字媒体艺术", "age": 30, "hire_years": 4.2, "work_years": 7.5,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["TypeScript", "React", "ECharts", "CSS", "数据可视化"], "projects": 11,
     "certificates": [], "tags": ["TypeScript", "数据可视化", "创新变革", "技术专家路线"]},
    {"no": 3010, "name": "赵一鸣", "gender": "male", "dept": "D004", "position": "P015", "level": "P5",
     "education": "bachelor", "school": "北京工业大学", "major": "软件工程", "age": 27, "hire_years": 2.6, "work_years": 4.5,
     "performance": "B", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["TypeScript", "React", "Vite", "CSS"], "projects": 5,
     "certificates": [], "tags": ["TypeScript", "主动进取", "学习敏锐度"]},
    {"no": 3011, "name": "郭雅静", "gender": "female", "dept": "D004", "position": "P016", "level": "P6",
     "education": "bachelor", "school": "西安交通大学", "major": "软件工程", "age": 32, "hire_years": 5.5, "work_years": 9.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["自动化测试", "Python", "性能测试", "接口测试", "CI/CD"], "projects": 10,
     "certificates": ["ISTQB"], "tags": ["项目管理", "严谨细致", "沉稳可靠", "技术专家路线"]},
    {"no": 3012, "name": "孙浩然", "gender": "male", "dept": "D004", "position": "P016", "level": "P4",
     "education": "bachelor", "school": "重庆大学", "major": "计算机科学", "age": 24, "hire_years": 0.9, "work_years": 1.5,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["接口测试", "Python", "自动化测试"], "projects": 1,
     "certificates": [], "tags": ["学习敏锐度", "开放包容"]},
    {"no": 3013, "name": "杨帆", "gender": "male", "dept": "D004", "position": "P017", "level": "P9",
     "education": "doctor", "school": "北京大学", "major": "计算机软件与理论", "age": 45, "hire_years": 11.5, "work_years": 19.0,
     "performance": "S", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["系统架构", "分布式", "云原生", "技术战略", "高并发"], "projects": 22,
     "certificates": ["正高级工程师"], "tags": ["系统架构", "战略思维", "创新变革", "技术专家路线"]},
    # ---------------- 市场营销部 ----------------
    {"no": 4001, "name": "何文静", "gender": "female", "dept": "D005", "position": "P018", "level": "M2",
     "education": "master", "school": "复旦大学", "major": "工商管理", "age": 42, "hire_years": 7.8, "work_years": 17.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["市场战略", "品牌管理", "渠道拓展", "团队管理"], "projects": 16,
     "certificates": [], "tags": ["战略思维", "团队管理", "沟通影响", "管理路线"]},
    {"no": 4002, "name": "曹阳", "gender": "male", "dept": "D005", "position": "P019", "level": "P6",
     "education": "bachelor", "school": "中国传媒大学", "major": "广告学", "age": 33, "hire_years": 4.6, "work_years": 9.5,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["品牌策划", "内容营销", "活动运营", "新媒体", "市场调研"], "projects": 12,
     "certificates": [], "tags": ["创新变革", "沟通影响", "主动进取", "复合型人才"]},
    {"no": 4003, "name": "王丽娟", "gender": "female", "dept": "D005", "position": "P020", "level": "P6",
     "education": "bachelor", "school": "上海外国语大学", "major": "市场营销", "age": 34, "hire_years": 5.8, "work_years": 10.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["客户管理", "需求对接", "商务谈判", "解决方案"], "projects": 14,
     "certificates": [], "tags": ["沟通影响", "业务洞察", "沉稳可靠", "复合型人才"]},
    {"no": 4004, "name": "李泽宇", "gender": "male", "dept": "D005", "position": "P019", "level": "P5",
     "education": "bachelor", "school": "暨南大学", "major": "新闻传播学", "age": 28, "hire_years": 2.8, "work_years": 5.0,
     "performance": "B", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["内容营销", "新媒体", "活动运营", "文案"], "projects": 6,
     "certificates": [], "tags": ["创新变革", "学习敏锐度", "开放包容"]},
    {"no": 4005, "name": "张文博", "gender": "male", "dept": "D005", "position": "P020", "level": "P5",
     "education": "bachelor", "school": "厦门大学", "major": "国际经济与贸易", "age": 29, "hire_years": 3.5, "work_years": 6.0,
     "performance": "C", "potential": "low", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["客户管理", "商务谈判"], "projects": 4,
     "certificates": [], "tags": ["沟通影响", "开放包容"]},
    # ---------------- 财务管理部 ----------------
    {"no": 5001, "name": "吴秀兰", "gender": "female", "dept": "D006", "position": "P021", "level": "M3",
     "education": "master", "school": "中央财经大学", "major": "会计学", "age": 50, "hire_years": 16.0, "work_years": 25.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["财务管理", "预算管理", "资金管理", "税务筹划"], "projects": 18,
     "certificates": ["注册会计师（CPA）", "高级会计师"], "tags": ["战略思维", "团队管理", "严谨细致", "管理路线"]},
    {"no": 5002, "name": "陈静怡", "gender": "female", "dept": "D006", "position": "P022", "level": "P6",
     "education": "master", "school": "上海财经大学", "major": "财务管理", "age": 32, "hire_years": 4.8, "work_years": 8.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["财务分析", "预算管理", "Excel", "SQL", "经营分析"], "projects": 10,
     "certificates": ["CMA", "中级会计师"], "tags": ["财务分析", "结构化思维", "主动进取", "技术专家路线"]},
    {"no": 5003, "name": "周立新", "gender": "male", "dept": "D006", "position": "P022", "level": "P6",
     "education": "bachelor", "school": "东北财经大学", "major": "会计学", "age": 37, "hire_years": 7.2, "work_years": 12.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["财务分析", "成本核算", "Excel", "预算管理"], "projects": 8,
     "certificates": ["中级会计师"], "tags": ["财务分析", "严谨细致", "沉稳可靠", "技术专家路线"]},
    {"no": 5004, "name": "许佳慧", "gender": "female", "dept": "D006", "position": "P022", "level": "P5",
     "education": "bachelor", "school": "江西财经大学", "major": "财务管理", "age": 27, "hire_years": 2.2, "work_years": 4.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["财务分析", "Excel", "预算管理"], "projects": 3,
     "certificates": ["初级会计师"], "tags": ["学习敏锐度", "严谨细致"]},
    {"no": 5005, "name": "刘伟东", "gender": "male", "dept": "D006", "position": "P022", "level": "P7",
     "education": "master", "school": "中国人民大学", "major": "金融学", "age": 39, "hire_years": 8.5, "work_years": 14.0,
     "performance": "A", "potential": "medium", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["财务分析", "投资测算", "经营分析", "SQL", "BI 工具"], "projects": 15,
     "certificates": ["CPA", "CFA Level II"], "tags": ["财务分析", "业务洞察", "沉稳可靠", "复合型人才"]},
    # ---------------- 生产运营部 ----------------
    {"no": 6001, "name": "孙国强", "gender": "male", "dept": "D007", "position": "P023", "level": "M2",
     "education": "bachelor", "school": "天津大学", "major": "机械制造及其自动化", "age": 46, "hire_years": 14.0, "work_years": 21.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["生产管理", "精益生产", "质量管理", "安全管理"], "projects": 19,
     "certificates": ["注册安全工程师", "六西格玛绿带"], "tags": ["团队管理", "推动执行", "沉稳可靠", "管理路线"]},
    {"no": 6002, "name": "马建军", "gender": "male", "dept": "D007", "position": "P024", "level": "M1",
     "education": "bachelor", "school": "河北工业大学", "major": "工业工程", "age": 38, "hire_years": 9.5, "work_years": 14.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["生产管理", "精益生产", "质量管理", "团队管理", "5S"], "projects": 13,
     "certificates": ["六西格玛绿带"], "tags": ["推动执行", "团队管理", "精益生产", "管理路线"]},
    {"no": 6003, "name": "王海涛", "gender": "male", "dept": "D007", "position": "P024", "level": "M1",
     "education": "bachelor", "school": "燕山大学", "major": "机械工程", "age": 35, "hire_years": 6.8, "work_years": 11.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["生产管理", "质量管理", "安全管理", "MES 系统"], "projects": 9,
     "certificates": ["中级工程师"], "tags": ["推动执行", "精益生产", "严谨细致", "管理路线"]},
    {"no": 6004, "name": "李红梅", "gender": "female", "dept": "D007", "position": "P024", "level": "M1",
     "education": "bachelor", "school": "天津工业大学", "major": "工业工程", "age": 33, "hire_years": 5.2, "work_years": 9.0,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "ready_2y",
     "skills": ["生产管理", "精益生产", "质量管理", "数据分析"], "projects": 8,
     "certificates": ["六西格玛绿带"], "tags": ["精益生产", "推动执行", "主动进取", "管理路线"]},
    {"no": 6005, "name": "赵德胜", "gender": "male", "dept": "D007", "position": "P024", "level": "M1",
     "education": "college", "school": "天津职业大学", "major": "机电一体化", "age": 41, "hire_years": 15.0, "work_years": 20.0,
     "performance": "B", "potential": "low", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["生产管理", "设备维护", "安全管理"], "projects": 11,
     "certificates": ["高级技师"], "tags": ["推动执行", "沉稳可靠"]},
    {"no": 6006, "name": "陈晓东", "gender": "male", "dept": "D007", "position": "P024", "level": "P6",
     "education": "bachelor", "school": "天津理工大学", "major": "工业工程", "age": 30, "hire_years": 3.8, "work_years": 7.0,
     "performance": "A", "potential": "high", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["生产管理", "精益生产", "MES 系统", "数据分析"], "projects": 6,
     "certificates": [], "tags": ["精益生产", "学习敏锐度", "主动进取", "技术专家路线"]},
    # ---------------- 法务合规部 ----------------
    {"no": 7001, "name": "刘雅芳", "gender": "female", "dept": "D008", "position": "P025", "level": "M2",
     "education": "master", "school": "中国政法大学", "major": "民商法学", "age": 43, "hire_years": 9.0, "work_years": 18.0,
     "performance": "A", "potential": "medium", "is_key_talent": True, "succession_ready": "ready_2y",
     "skills": ["法律事务", "合规管理", "风险控制", "合同管理"], "projects": 17,
     "certificates": ["法律职业资格证书", "企业法律顾问"], "tags": ["战略思维", "团队管理", "严谨细致", "管理路线"]},
    {"no": 7002, "name": "杜宇航", "gender": "male", "dept": "D008", "position": "P026", "level": "P6",
     "education": "master", "school": "华东政法大学", "major": "经济法学", "age": 32, "hire_years": 4.2, "work_years": 8.0,
     "performance": "A", "potential": "high", "is_key_talent": True, "succession_ready": "ready_1y",
     "skills": ["合同法", "数据合规", "个人信息保护", "法律文书", "风险识别"], "projects": 11,
     "certificates": ["法律职业资格证书", "CIPP/E"], "tags": ["数据合规", "结构化思维", "严谨细致", "技术专家路线"]},
    {"no": 7003, "name": "范晓丽", "gender": "female", "dept": "D008", "position": "P026", "level": "P5",
     "education": "master", "school": "西南政法大学", "major": "诉讼法学", "age": 28, "hire_years": 2.5, "work_years": 4.5,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["合同法", "法律文书", "劳动争议"], "projects": 5,
     "certificates": ["法律职业资格证书"], "tags": ["学习敏锐度", "严谨细致", "沉稳可靠"]},
    {"no": 7004, "name": "高文斌", "gender": "male", "dept": "D008", "position": "P026", "level": "P6",
     "education": "master", "school": "南京大学", "major": "国际法学", "age": 35, "hire_years": 5.5, "work_years": 10.0,
     "performance": "B", "potential": "medium", "is_key_talent": False, "succession_ready": "not_ready",
     "skills": ["合同法", "合规管理", "仲裁诉讼", "法律文书"], "projects": 9,
     "certificates": ["法律职业资格证书"], "tags": ["严谨细致", "沟通影响", "技术专家路线"]},
    # ---------------- 离职/待离职样本（供人才流失分析）----------------
    {"no": 1003 + 9000, "name": "邱志豪", "gender": "male", "dept": "D005", "position": "P020", "level": "P5",
     "education": "bachelor", "school": "湖南大学", "major": "市场营销", "age": 29, "hire_years": 2.0, "work_years": 6.0,
     "performance": "B", "potential": "medium", "status": "resigned", "leave_reason": "个人职业发展", "is_key_talent": False,
     "succession_ready": "not_ready",
     "skills": ["客户管理", "商务谈判"], "projects": 3, "certificates": [], "tags": ["沟通影响", "开放包容"]},
    {"no": 1003 + 9001, "name": "田佳琪", "gender": "female", "dept": "D004", "position": "P015", "level": "P5",
     "education": "bachelor", "school": "南京艺术学院", "major": "视觉传达设计", "age": 26, "hire_years": 1.6, "work_years": 3.5,
     "performance": "C", "potential": "low", "status": "resigned", "leave_reason": "绩效未达标协商解除", "is_key_talent": False,
     "succession_ready": "not_ready",
     "skills": ["TypeScript", "CSS", "React"], "projects": 2, "certificates": [], "tags": ["开放包容"]},
]


# ---------------------------------------------------------------------------
# 课程（10 门）
# ---------------------------------------------------------------------------
COURSES: list[dict] = [
    {"code": "CRS2026001", "title": "数字化转型顶层设计与实施路径",
     "subtitle": "从战略规划到落地执行的完整方法论",
     "category": "digital", "course_type": "video", "difficulty": "advanced",
     "lecturer": "黄志远", "lecturer_title": "数字化转型总监", "duration_minutes": 180, "credit": 3.0,
     "dimension": "innovation", "related_skills": ["数字化转型", "企业架构", "项目管理"],
     "target_levels": ["P6", "P7", "P8", "M1", "M2"],
     "description": "系统讲解数字化转型的顶层设计方法，涵盖战略解码、架构蓝图、实施路线图、组织保障与成效评估。结合集团数字化转型真实案例，剖析转型过程中的典型陷阱与应对策略，帮助学员建立端到端的转型思维框架。",
     "objective": "掌握数字化转型的整体方法论；能够独立编制数字化转型规划；理解企业架构在转型中的核心作用。",
     "outline": ["数字化转型的时代背景与政策要求", "战略解码与转型目标设定", "企业架构方法论（业务/应用/数据/技术）", "实施路线图与项目群管理", "组织保障与变革管理", "成效评估与持续优化"],
     "is_recommended": True, "is_mandatory": False, "rating": 4.7},
    {"code": "CRS2026002", "title": "大模型应用开发实战：RAG 与智能体",
     "subtitle": "从零构建企业级检索增强生成系统",
     "category": "digital", "course_type": "mixed", "difficulty": "expert",
     "lecturer": "林俊杰", "lecturer_title": "AI 算法专家", "duration_minutes": 240, "credit": 4.0,
     "dimension": "skill", "related_skills": ["Python", "大模型微调", "RAG 检索增强", "Prompt 工程"],
     "target_levels": ["P5", "P6", "P7", "P8"],
     "description": "本课程面向有一定开发基础的学员，系统讲解大模型应用开发的核心技术栈。课程包含 RAG 检索增强生成的完整链路（文档解析、切片、向量化、混合召回、重排、生成），以及基于 LangGraph 的多智能体工作流设计与实现。通过企业人才知识库问答、简历解析两个实战项目，帮助学员掌握可落地的工程能力。",
     "objective": "掌握 RAG 系统的完整实现链路；能够设计并实现多智能体工作流；理解提示词工程与效果评测方法。",
     "outline": ["大模型能力边界与选型策略", "文档解析与语义切片", "Embedding 与向量检索", "混合召回与重排优化", "Prompt 工程与幻觉抑制", "LangGraph 多智能体工作流", "效果评测与持续迭代", "实战：人才知识库问答系统"],
     "is_recommended": True, "is_mandatory": False, "rating": 4.9},
    {"code": "CRS2026003", "title": "精益生产与现场改善",
     "subtitle": "消除浪费、提升效率的实战方法",
     "category": "professional", "course_type": "video", "difficulty": "intermediate",
     "lecturer": "马建军", "lecturer_title": "生产运营主管", "duration_minutes": 150, "credit": 2.5,
     "dimension": "execution", "related_skills": ["精益生产", "质量管理", "生产管理"],
     "target_levels": ["P4", "P5", "P6", "M1"],
     "description": "课程围绕精益生产的核心理念与工具展开，系统讲解七大浪费识别、价值流图分析、标准化作业、快速换模、看板管理与 5S 推行方法。通过车间现场的真实改善案例，展示从问题发现到效果验证的完整闭环，帮助学员在现场管理中快速找到改善切入点。",
     "objective": "掌握精益生产核心工具；能够独立开展价值流分析；具备现场改善项目推进能力。",
     "outline": ["精益生产理念与七大浪费", "价值流图绘制与分析", "标准化作业与线平衡", "快速换模（SMED）", "看板管理与拉动生产", "5S 与目视化管理", "改善提案与激励机制"],
     "is_recommended": False, "is_mandatory": True, "rating": 4.5},
    {"code": "CRS2026004", "title": "绩效管理：从目标设定到结果应用",
     "subtitle": "让绩效管理真正驱动业务增长",
     "category": "management", "course_type": "live", "difficulty": "intermediate",
     "lecturer": "张伟强", "lecturer_title": "资深 HRBP", "duration_minutes": 120, "credit": 2.0,
     "dimension": "management", "related_skills": ["绩效管理", "目标管理", "绩效面谈"],
     "target_levels": ["M1", "M2", "P6", "P7"],
     "description": "课程从管理者视角出发，讲解绩效管理的完整闭环：目标设定（OKR 与 KPI 的适用场景）、过程辅导、考核评价、绩效校准、结果反馈与面谈技巧。重点解决管理者在绩效面谈中“不敢谈、不会谈”的痛点，通过角色扮演与案例分析，提升管理者的绩效辅导能力。",
     "objective": "掌握绩效目标设定方法；能够开展有效的绩效面谈；理解绩效结果在人才管理中的应用。",
     "outline": ["绩效管理的本质与常见误区", "目标设定：从战略到个人", "过程辅导与关键节点", "考核评价与绩效校准", "绩效面谈的技巧与话术", "绩效结果应用与低绩效管理"],
     "is_recommended": True, "is_mandatory": True, "rating": 4.6},
    {"code": "CRS2026005", "title": "数据治理体系与数据资产管理",
     "subtitle": "让数据成为可信赖的生产要素",
     "category": "digital", "course_type": "video", "difficulty": "advanced",
     "lecturer": "吴海鹏", "lecturer_title": "数据治理专家", "duration_minutes": 200, "credit": 3.0,
     "dimension": "professional", "related_skills": ["数据治理", "数据标准", "主数据"],
     "target_levels": ["P5", "P6", "P7", "P8"],
     "description": "课程系统讲解数据治理的框架与实践，涵盖数据战略、组织体系、数据标准、主数据管理、元数据管理、数据质量管理、数据安全与合规七大领域。结合企业数据治理项目的实施经验，讲解如何从 0 到 1 建立数据治理体系，并通过数据资产目录实现数据价值的可视化。",
     "objective": "理解数据治理整体框架；掌握数据标准与主数据管理方法；能够推动数据质量专项治理。",
     "outline": ["数据治理框架与成熟度评估", "数据治理组织与制度体系", "数据标准与业务术语", "主数据管理与数据集成", "元数据与数据血缘", "数据质量管理方法", "数据安全分级与合规", "数据资产目录建设"],
     "is_recommended": False, "is_mandatory": False, "rating": 4.4},
    {"code": "CRS2026006", "title": "人才盘点与九宫格应用",
     "subtitle": "识别关键人才、构建人才梯队",
     "category": "professional", "course_type": "mixed", "difficulty": "intermediate",
     "lecturer": "李慧敏", "lecturer_title": "组织发展专家", "duration_minutes": 100, "credit": 2.0,
     "dimension": "professional", "related_skills": ["人才盘点", "组织诊断", "九宫格", "继任计划"],
     "target_levels": ["P5", "P6", "P7", "M1", "M2"],
     "description": "课程讲解人才盘点的完整流程与方法，包括盘点维度设计（绩效、潜力、能力）、九宫格模型的应用、盘点会议的组织与校准、盘点结果的应用（继任计划、发展计划、激励保留）。通过真实盘点案例，展示如何避免盘点流于形式，让盘点真正成为人才决策的依据。",
     "objective": "掌握人才盘点流程与方法；能够组织有效的盘点校准会；能够基于盘点结果制定人才发展计划。",
     "outline": ["人才盘点的价值与误区", "盘点维度设计与评价标准", "绩效与潜力的评估方法", "九宫格模型详解", "盘点会议的组织与校准", "盘点结果应用：继任与发展", "人才梯队建设"],
     "is_recommended": True, "is_mandatory": False, "rating": 4.8},
    {"code": "CRS2026007", "title": "数据合规与个人信息保护实务",
     "subtitle": "AI 时代企业的合规必修课",
     "category": "compliance", "course_type": "live", "difficulty": "intermediate",
     "lecturer": "杜宇航", "lecturer_title": "法务合规专家", "duration_minutes": 90, "credit": 1.5,
     "dimension": "ethics", "related_skills": ["数据合规", "个人信息保护", "合同法"],
     "target_levels": ["P4", "P5", "P6", "P7", "M1", "M2"],
     "description": "课程围绕《网络安全法》《数据安全法》《个人信息保护法》三部核心法律，讲解企业在数据收集、存储、使用、共享、跨境传输各环节的合规要求。重点解析人工智能应用场景下的个人信息保护影响评估、自动化决策合规、算法透明度等新兴问题，配合典型处罚案例，提升学员的合规风险识别能力。",
     "objective": "掌握数据合规的核心法律要求；能够识别业务场景中的合规风险；了解 AI 应用的合规要点。",
     "outline": ["数据合规法律体系概览", "个人信息处理的合法性基础", "数据分类分级与保护措施", "数据共享与跨境传输", "AI 应用中的个人信息保护", "个人信息保护影响评估（PIA）", "典型违规案例解析"],
     "is_recommended": False, "is_mandatory": True, "rating": 4.6},
    {"code": "CRS2026008", "title": "结构化思维与高效表达",
     "subtitle": "让汇报更有逻辑、更有说服力",
     "category": "general", "course_type": "video", "difficulty": "beginner",
     "lecturer": "孙丽华", "lecturer_title": "培训发展专家", "duration_minutes": 80, "credit": 1.5,
     "dimension": "communication", "related_skills": ["结构化思维", "沟通表达", "汇报技巧"],
     "target_levels": ["P4", "P5", "P6", "P7"],
     "description": "课程讲解结构化思维的核心方法（金字塔原理、MECE 原则、SCQA 框架），并结合工作汇报、方案撰写、会议发言等真实场景，讲解如何快速组织思路、提炼观点、清晰表达。课程包含大量练习与案例点评，帮助学员将方法论转化为可复用的表达习惯。",
     "objective": "掌握金字塔原理与 MECE 原则；能够快速搭建汇报框架；提升书面与口头表达的清晰度。",
     "outline": ["为什么需要结构化思维", "金字塔原理：结论先行、以上统下", "MECE 原则与问题拆解", "SCQA 框架与开场设计", "工作汇报的结构化表达", "方案撰写与 PPT 呈现"],
     "is_recommended": True, "is_mandatory": False, "rating": 4.7},
    {"code": "CRS2026009", "title": "非财务人员的财务管理",
     "subtitle": "读懂三张报表，做对经营决策",
     "category": "professional", "course_type": "video", "difficulty": "beginner",
     "lecturer": "陈静怡", "lecturer_title": "高级财务分析师", "duration_minutes": 120, "credit": 2.0,
     "dimension": "professional", "related_skills": ["财务分析", "预算管理", "成本管控"],
     "target_levels": ["P4", "P5", "P6", "M1", "M2"],
     "description": "本课程面向非财务背景的管理人员与业务骨干，用通俗的语言讲解资产负债表、利润表、现金流量表的核心逻辑与阅读方法，帮助学员理解收入、成本、费用、利润、现金流之间的关系。结合业务场景，讲解如何用财务思维评估项目价值、控制成本、提升经营效益。",
     "objective": "能够读懂三张财务报表；理解关键财务指标的业务含义；建立财务思维与成本意识。",
     "outline": ["财务与业务的关系", "资产负债表：企业的家底", "利润表：企业的成绩单", "现金流量表：企业的血液", "关键财务指标解读", "项目投资回报分析", "成本管控实践"],
     "is_recommended": False, "is_mandatory": False, "rating": 4.3},
    {"code": "CRS2026010", "title": "新员工入职引导：文化与制度",
     "subtitle": "快速融入、规范起步",
     "category": "general", "course_type": "micro", "difficulty": "beginner",
     "lecturer": "马晓燕", "lecturer_title": "培训发展专员", "duration_minutes": 60, "credit": 1.0,
     "dimension": "learning", "related_skills": ["企业文化", "规章制度", "职业素养"],
     "target_levels": ["P4"],
     "description": "面向新入职员工，系统介绍公司发展历程、组织架构、企业文化、核心价值观与行为规范，讲解考勤休假、薪酬福利、绩效考核、培训发展、信息安全等人力资源制度要点，帮助新员工快速了解公司、融入团队、规范开展工作。",
     "objective": "了解公司概况与企业文化；熟悉核心规章制度；掌握日常办公系统与流程。",
     "outline": ["公司发展历程与组织架构", "企业文化与核心价值观", "员工行为规范", "考勤休假与薪酬福利制度", "绩效考核与晋升发展", "信息安全与保密要求", "办公系统与常用流程"],
     "is_recommended": False, "is_mandatory": True, "rating": 4.2},
]


# ---------------------------------------------------------------------------
# 测评题库（6 套试卷 / 30 道题）
# ---------------------------------------------------------------------------
#: 每道题：type/dimension/difficulty/stem/options/answer/analysis/score
ASSESSMENTS: list[dict] = [
    {"code": "ASM2026001", "name": "管理者领导力综合测评", "category": "management",
     "description": "面向 M1 及以上管理者的领导力综合测评，覆盖团队管理、目标管理、沟通影响、决策判断四个维度，用于管理岗选拔与领导力发展诊断。",
     "target_levels": ["M1", "M2", "M3"], "dimensions": ["management", "communication", "execution", "innovation"],
     "paper": {"code": "PPR2026001", "name": "管理者领导力测评卷（中级）", "target_level": "M1", "duration_minutes": 60, "pass_score": 60},
     "questions": [
         {"type": "single", "dimension": "management", "difficulty": "intermediate", "score": 10,
          "stem": "团队中有一名骨干员工近期绩效明显下滑，作为管理者，你的第一步应该是什么？",
          "options": [{"key": "A", "text": "立即启动绩效改进计划并书面告知"},
                      {"key": "B", "text": "与其进行一对一沟通，了解绩效下滑的真实原因"},
                      {"key": "C", "text": "在团队会议上提醒所有人注意绩效表现"},
                      {"key": "D", "text": "将其工作分配给其他成员以避免影响进度"}],
          "answer": "B", "analysis": "绩效问题的诊断应先于干预。一对一沟通是了解真实原因（个人、家庭、工作负荷、目标不清等）的必要手段，是后续所有管理动作的前提。",
          "knowledge_point": "绩效诊断"},
         {"type": "single", "dimension": "management", "difficulty": "advanced", "score": 10,
          "stem": "你接手一个新团队，团队内部存在明显的小团体现象且协作效率低。最有效的切入方式是？",
          "options": [{"key": "A", "text": "立即重组团队，拆分小团体"},
                      {"key": "B", "text": "设计需要跨小团体协作的共同目标与任务"},
                      {"key": "C", "text": "分别找小团体负责人谈话，要求其配合"},
                      {"key": "D", "text": "暂时不管，等团队自行调整"}],
          "answer": "B", "analysis": "通过共同目标创造协作必要性，是化解小团体隔阂成本最低、副作用最小的方式。直接重组或施压容易引发对抗。",
          "knowledge_point": "团队融合"},
         {"type": "multiple", "dimension": "communication", "difficulty": "intermediate", "score": 10,
          "stem": "以下哪些做法有助于提升跨部门沟通的效率？（多选）",
          "options": [{"key": "A", "text": "提前明确沟通目标与需要对方决策的事项"},
                      {"key": "B", "text": "只邀请对方部门负责人参加"},
                      {"key": "C", "text": "准备必要的数据与方案备选"},
                      {"key": "D", "text": "会后形成书面纪要与待办清单"}],
          "answer": "A,C,D", "analysis": "提前明确目标、准备充分材料、会后形成纪要都是高效沟通的关键。仅邀请负责人会遗漏执行层信息，反而降低落地效率。",
          "knowledge_point": "跨部门协作"},
         {"type": "judge", "dimension": "management", "difficulty": "beginner", "score": 10,
          "stem": "管理者应该把所有重要决策都集中在自己手中，以保证决策效率和质量。",
          "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
          "answer": "F", "analysis": "过度集权会压制团队能动性、形成决策瓶颈。有效的授权与决策分层是管理者的核心能力。",
          "knowledge_point": "授权管理"},
         {"type": "subjective", "dimension": "execution", "difficulty": "advanced", "score": 10,
          "stem": "请简述你会如何为一个跨部门项目设定目标并跟踪执行？请结合具体做法说明。",
          "options": [], "answer": "参考答案要点：（1）目标设定：与相关方共同明确项目目标，符合 SMART 原则，拆解里程碑；（2）角色分工：明确各参与方职责与交付物；（3）跟踪机制：建立周例会、看板、风险台账；（4）激励与约束：将项目任务纳入绩效；（5）复盘：阶段复盘与结项复盘。",
          "analysis": "考察目标管理、过程跟踪、协同机制的完整性，答案应体现可操作的具体做法。",
          "knowledge_point": "目标管理"},
     ]},
    {"code": "ASM2026002", "name": "AI 算法工程能力测评", "category": "professional",
     "description": "面向算法工程师的专业能力测评，覆盖大模型、RAG、向量检索、深度学习基础，用于技术岗位招聘与能力分级。",
     "target_levels": ["P5", "P6", "P7"], "dimensions": ["professional", "skill", "learning"],
     "paper": {"code": "PPR2026002", "name": "AI 算法工程测评卷（高级）", "target_level": "P6", "duration_minutes": 75, "pass_score": 65},
     "questions": [
         {"type": "single", "dimension": "professional", "difficulty": "advanced", "score": 10,
          "stem": "在 RAG 系统中，检索召回质量不佳时，以下最优先排查的环节是？",
          "options": [{"key": "A", "text": "生成阶段的大模型温度参数"},
                      {"key": "B", "text": "文档切片策略与 Embedding 模型匹配度"},
                      {"key": "C", "text": "前端展示样式"},
                      {"key": "D", "text": "用户提问的长度"}],
          "answer": "B", "analysis": "RAG 的效果上限由召回决定。切片粒度过大/过小、Embedding 模型与领域不匹配是召回质量不佳最常见的原因。",
          "knowledge_point": "RAG 检索"},
         {"type": "single", "dimension": "skill", "difficulty": "intermediate", "score": 10,
          "stem": "关于 LoRA 微调，下列描述正确的是？",
          "options": [{"key": "A", "text": "LoRA 通过低秩分解注入可训练参数，显著降低显存需求"},
                      {"key": "B", "text": "LoRA 必须冻结全部原始参数且不可合并回主模型"},
                      {"key": "C", "text": "LoRA 只能用于图像模型"},
                      {"key": "D", "text": "LoRA 会大幅增加推理时延"}],
          "answer": "A", "analysis": "LoRA 在权重旁注入低秩矩阵，仅训练少量参数；训练完成后可合并回主模型，推理无额外时延。",
          "knowledge_point": "参数高效微调"},
         {"type": "multiple", "dimension": "skill", "difficulty": "advanced", "score": 10,
          "stem": "以下哪些措施可以有效抑制大模型幻觉？（多选）",
          "options": [{"key": "A", "text": "要求模型仅基于检索到的资料作答并标注引用"},
                      {"key": "B", "text": "提高 temperature 让回答更丰富"},
                      {"key": "C", "text": "在 Prompt 中明确无信息时的兜底话术"},
                      {"key": "D", "text": "对输出做事实一致性校验"}],
          "answer": "A,C,D", "analysis": "提高 temperature 会增加随机性，反而放大幻觉。基于检索、兜底策略、输出校验是三类有效手段。",
          "knowledge_point": "幻觉抑制"},
         {"type": "single", "dimension": "professional", "difficulty": "intermediate", "score": 10,
          "stem": "向量检索中使用余弦相似度而非欧氏距离的前提条件是？",
          "options": [{"key": "A", "text": "向量维度较低"},
                      {"key": "B", "text": "向量已做归一化处理"},
                      {"key": "C", "text": "数据量小于一百万"},
                      {"key": "D", "text": "使用 GPU 加速"}],
          "answer": "B", "analysis": "当向量归一化为单位长度时，余弦相似度与欧氏距离单调等价，可互换使用。",
          "knowledge_point": "向量检索基础"},
         {"type": "subjective", "dimension": "innovation", "difficulty": "expert", "score": 10,
          "stem": "请设计一个面向企业人才知识库的 RAG 问答方案，说明切片策略、召回策略与效果评测方案。",
          "options": [], "answer": "参考答案要点：（1）切片：按章节语义切分，长度 300-500 字，重叠 50-80 字，保留标题层级元数据；（2）召回：语义检索 + 关键词检索（BM25）混合，RRF 融合，Top20 召回后重排取 Top5；（3）生成：Prompt 约束基于资料作答并输出引用；（4）评测：构建问答对评测集，评估召回率、答案忠实度、引用准确率。",
          "analysis": "考察方案的完整性与工程可行性，应覆盖切片、召回、生成、评测四个环节。",
          "knowledge_point": "RAG 系统设计"},
     ]},
    {"code": "ASM2026003", "name": "数字化素养通用测评", "category": "digital",
     "description": "面向全员的基础数字化素养测评，覆盖数据意识、数字工具应用、信息安全意识，用于数字化能力摸底与培训需求诊断。",
     "target_levels": ["P4", "P5", "P6", "M1"], "dimensions": ["digital", "learning", "ethics"],
     "paper": {"code": "PPR2026003", "name": "数字化素养测评卷（通用）", "target_level": "P5", "duration_minutes": 40, "pass_score": 60},
     "questions": [
         {"type": "single", "dimension": "digital", "difficulty": "beginner", "score": 10,
          "stem": "关于数据可视化图表选择，展示“部分与整体关系”最适合的图表类型是？",
          "options": [{"key": "A", "text": "折线图"}, {"key": "B", "text": "饼图或环形图"},
                      {"key": "C", "text": "散点图"}, {"key": "D", "text": "雷达图"}],
          "answer": "B", "analysis": "饼图/环形图直观表达各部分占整体的比例；折线图适合趋势，散点图适合相关性，雷达图适合多维对比。",
          "knowledge_point": "数据可视化"},
         {"type": "single", "dimension": "ethics", "difficulty": "intermediate", "score": 10,
          "stem": "同事要求你通过即时通讯工具发送一份包含员工身份证号的表格用于“临时核对”，正确做法是？",
          "options": [{"key": "A", "text": "直接发送，同事之间无需顾虑"},
                      {"key": "B", "text": "脱敏后再发送，或通过公司授权系统按权限共享"},
                      {"key": "C", "text": "发送加密压缩包并口头告知密码"},
                      {"key": "D", "text": "截图后发送图片"}],
          "answer": "B", "analysis": "个人敏感信息不得通过非授权渠道传输。脱敏处理或使用公司授权系统是合规做法，截图同样构成信息泄露。",
          "knowledge_point": "信息安全"},
         {"type": "judge", "dimension": "digital", "difficulty": "beginner", "score": 10,
          "stem": "数据分析中，相关关系可以等同于因果关系。",
          "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
          "answer": "F", "analysis": "相关不等于因果。判断因果关系需要排除混杂因素，或通过实验设计验证。",
          "knowledge_point": "数据分析思维"},
         {"type": "multiple", "dimension": "digital", "difficulty": "intermediate", "score": 10,
          "stem": "使用 AI 助手辅助撰写人才分析报告时，以下哪些做法是恰当的？（多选）",
          "options": [{"key": "A", "text": "对 AI 生成的数字与结论进行人工核实"},
                      {"key": "B", "text": "直接将 AI 输出作为最终定稿上报"},
                      {"key": "C", "text": "明确标注哪些内容由 AI 生成"},
                      {"key": "D", "text": "在输入中避免包含未脱敏的个人敏感信息"}],
          "answer": "A,C,D", "analysis": "AI 输出必须经人工核实、明确标识，且输入不应包含敏感信息；直接定稿上报存在事实错误与责任风险。",
          "knowledge_point": "AI 应用规范"},
         {"type": "single", "dimension": "learning", "difficulty": "beginner", "score": 10,
          "stem": "面对一项全新的数字化工具，最高效的入门方式是？",
          "options": [{"key": "A", "text": "等待公司统一培训"},
                      {"key": "B", "text": "结合具体工作任务边用边学，查阅官方文档与示例"},
                      {"key": "C", "text": "先系统学完全部功能手册再上手"},
                      {"key": "D", "text": "请同事代为操作"}],
          "answer": "B", "analysis": "以任务为驱动的学习方式反馈最快、留存率最高；等培训或通读手册效率较低。",
          "knowledge_point": "学习方法"},
     ]},
    {"code": "ASM2026004", "name": "专业技术能力测评（后端方向）", "category": "professional",
     "description": "面向后端开发工程师的专业能力测评，覆盖 Python、数据库、并发、系统设计，用于技术岗位招聘与职级评定。",
     "target_levels": ["P4", "P5", "P6", "P7"], "dimensions": ["professional", "skill", "execution"],
     "paper": {"code": "PPR2026004", "name": "后端工程能力测评卷（中级）", "target_level": "P5", "duration_minutes": 70, "pass_score": 60},
     "questions": [
         {"type": "single", "dimension": "skill", "difficulty": "intermediate", "score": 10,
          "stem": "在 FastAPI 中，以下哪个关键字用于定义异步路由处理函数？",
          "options": [{"key": "A", "text": "def"}, {"key": "B", "text": "async def"},
                      {"key": "C", "text": "await def"}, {"key": "D", "text": "yield def"}],
          "answer": "B", "analysis": "FastAPI 支持同步与异步路由，异步路由使用 async def 定义，可配合 await 调用异步 IO。",
          "knowledge_point": "FastAPI"},
         {"type": "single", "dimension": "professional", "difficulty": "advanced", "score": 10,
          "stem": "MySQL InnoDB 中，关于事务隔离级别 READ COMMITTED 与 REPEATABLE READ 的差异，正确的是？",
          "options": [{"key": "A", "text": "READ COMMITTED 可能产生不可重复读，REPEATABLE READ 不会"},
                      {"key": "B", "text": "REPEATABLE READ 一定不会产生幻读"},
                      {"key": "C", "text": "两者完全相同"},
                      {"key": "D", "text": "READ COMMITTED 隔离级别更高"}],
          "answer": "A", "analysis": "READ COMMITTED 下同一事务内两次读取可能看到不同结果（不可重复读）；InnoDB 的 REPEATABLE READ 通过 MVCC + 间隙锁在很大程度上避免了幻读，但并非绝对。",
          "knowledge_point": "数据库事务"},
         {"type": "multiple", "dimension": "skill", "difficulty": "intermediate", "score": 10,
          "stem": "以下哪些是 SQLAlchemy 中避免 N+1 查询的有效手段？（多选）",
          "options": [{"key": "A", "text": "使用 selectinload 预加载关联集合"},
                      {"key": "B", "text": "使用 joinedload 进行连接预加载"},
                      {"key": "C", "text": "在循环中逐条查询关联对象"},
                      {"key": "D", "text": "合理设置 lazy 加载策略"}],
          "answer": "A,B,D", "analysis": "在循环中逐条查询关联对象正是 N+1 的来源。预加载与合理的 lazy 策略是解决手段。",
          "knowledge_point": "ORM 性能"},
         {"type": "judge", "dimension": "professional", "difficulty": "beginner", "score": 10,
          "stem": "在异步框架中执行阻塞式 IO 操作（如 time.sleep）不会影响其他请求的处理。",
          "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
          "answer": "F", "analysis": "阻塞式 IO 会占用事件循环线程，导致其他协程无法调度。应使用 asyncio.sleep 或放入线程池执行。",
          "knowledge_point": "异步编程"},
         {"type": "subjective", "dimension": "execution", "difficulty": "advanced", "score": 10,
          "stem": "请说明如何为一个高并发接口设计限流与降级方案。",
          "options": [], "answer": "参考答案要点：（1）限流维度：按 IP、用户、接口分别限流；（2）算法：令牌桶/滑动窗口，Redis 分布式计数；（3）超限响应：返回 429 与 Retry-After；（4）降级：核心链路保底、非核心开关关闭、返回缓存或默认值；（5）熔断：失败率超阈值快速失败；（6）监控告警：限流触发率、错误率、P99 时延。",
          "analysis": "考察高可用设计的系统性，应覆盖限流算法、降级策略、熔断与可观测性。",
          "knowledge_point": "高可用设计"},
     ]},
    {"code": "ASM2026005", "name": "职业性格与团队角色测评", "category": "personality",
     "description": "基于职业性格与团队角色理论的测评，帮助识别个体的行为风格、协作偏好与适配岗位类型，用于团队组建与人才配置参考。",
     "target_levels": ["P4", "P5", "P6", "P7", "M1", "M2"], "dimensions": ["communication", "ethics", "learning"],
     "paper": {"code": "PPR2026005", "name": "职业性格测评卷（通用）", "target_level": "P5", "duration_minutes": 30, "pass_score": 0},
     "questions": [
         {"type": "scale", "dimension": "communication", "difficulty": "beginner", "score": 10,
          "stem": "在团队讨论中，我更倾向于先充分倾听各方观点，再表达自己的判断。",
          "options": [{"key": "A", "text": "完全不符合"}, {"key": "B", "text": "较不符合"},
                      {"key": "C", "text": "一般"}, {"key": "D", "text": "较符合"}, {"key": "E", "text": "完全符合"}],
          "answer": "E", "analysis": "量表题无标准答案，用于刻画倾听倾向。分数越高表示越倾向于先听后说。",
          "knowledge_point": "沟通风格"},
         {"type": "scale", "dimension": "learning", "difficulty": "beginner", "score": 10,
          "stem": "面对不熟悉的领域，我会主动寻找学习资源并快速上手实践。",
          "options": [{"key": "A", "text": "完全不符合"}, {"key": "B", "text": "较不符合"},
                      {"key": "C", "text": "一般"}, {"key": "D", "text": "较符合"}, {"key": "E", "text": "完全符合"}],
          "answer": "E", "analysis": "量表题，刻画学习敏锐度与主动性。",
          "knowledge_point": "学习倾向"},
         {"type": "scale", "dimension": "execution", "difficulty": "beginner", "score": 10,
          "stem": "在任务推进中，我习惯于提前识别风险并准备备选方案。",
          "options": [{"key": "A", "text": "完全不符合"}, {"key": "B", "text": "较不符合"},
                      {"key": "C", "text": "一般"}, {"key": "D", "text": "较符合"}, {"key": "E", "text": "完全符合"}],
          "answer": "D", "analysis": "量表题，刻画计划性与风险意识。",
          "knowledge_point": "执行风格"},
         {"type": "scale", "dimension": "ethics", "difficulty": "beginner", "score": 10,
          "stem": "当工作结果与预期目标出现偏差时，我会主动上报而非隐瞒。",
          "options": [{"key": "A", "text": "完全不符合"}, {"key": "B", "text": "较不符合"},
                      {"key": "C", "text": "一般"}, {"key": "D", "text": "较符合"}, {"key": "E", "text": "完全符合"}],
          "answer": "E", "analysis": "量表题，刻画诚信与责任意识。",
          "knowledge_point": "职业操守"},
         {"type": "scale", "dimension": "innovation", "difficulty": "beginner", "score": 10,
          "stem": "我经常提出改进现有工作方式的新想法，并尝试推动落地。",
          "options": [{"key": "A", "text": "完全不符合"}, {"key": "B", "text": "较不符合"},
                      {"key": "C", "text": "一般"}, {"key": "D", "text": "较符合"}, {"key": "E", "text": "完全符合"}],
          "answer": "D", "analysis": "量表题，刻画创新倾向与行动力。",
          "knowledge_point": "创新倾向"},
     ]},
    {"code": "ASM2026006", "name": "高潜人才潜力评估", "category": "potential",
     "description": "面向高潜人才识别的潜力评估，覆盖学习敏锐度、责任担当、跨界思维、影响力四个维度，用于后备人才选拔与培养规划。",
     "target_levels": ["P5", "P6", "P7"], "dimensions": ["learning", "innovation", "communication", "execution"],
     "paper": {"code": "PPR2026006", "name": "高潜人才潜力评估卷", "target_level": "P6", "duration_minutes": 50, "pass_score": 60},
     "questions": [
         {"type": "single", "dimension": "learning", "difficulty": "advanced", "score": 10,
          "stem": "以下哪种经历最能体现一个人的学习敏锐度？",
          "options": [{"key": "A", "text": "在同一岗位连续工作十年且表现稳定"},
                      {"key": "B", "text": "被派往陌生业务领域，半年内独立带团队打开局面"},
                      {"key": "C", "text": "参加大量培训并取得多个证书"},
                      {"key": "D", "text": "在熟悉领域多次超额完成指标"}],
          "answer": "B", "analysis": "学习敏锐度体现在陌生情境中的快速适应与迁移能力，而非证书数量或熟悉领域的重复成功。",
          "knowledge_point": "学习敏锐度"},
         {"type": "single", "dimension": "execution", "difficulty": "intermediate", "score": 10,
          "stem": "一个高潜人才在项目中主动承担了超出职责范围的协调工作并推动落地，这主要体现了？",
          "options": [{"key": "A", "text": "越权行为"}, {"key": "B", "text": "责任担当与影响力"},
                      {"key": "C", "text": "缺乏边界意识"}, {"key": "D", "text": "表现欲过强"}],
          "answer": "B", "analysis": "在组织需要时主动补位并推动结果，是责任担当与影响力的典型体现，是高潜的重要信号。",
          "knowledge_point": "责任担当"},
         {"type": "multiple", "dimension": "innovation", "difficulty": "advanced", "score": 10,
          "stem": "识别高潜人才时，以下哪些信号值得重点关注？（多选）",
          "options": [{"key": "A", "text": "持续寻求反馈并快速调整行为"},
                      {"key": "B", "text": "在模糊情境中能主动定义问题"},
                      {"key": "C", "text": "只愿意做擅长的事情"},
                      {"key": "D", "text": "能够影响平级与上级推动事情落地"}],
          "answer": "A,B,D", "analysis": "持续学习调整、定义模糊问题、横向影响力都是高潜信号；回避挑战则是反向信号。",
          "knowledge_point": "高潜识别"},
         {"type": "judge", "dimension": "communication", "difficulty": "intermediate", "score": 10,
          "stem": "高潜人才的判断应以当前绩效为唯一依据。",
          "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
          "answer": "F", "analysis": "高绩效不等于高潜力。潜力评估关注未来成长空间，需综合学习敏锐度、担当、影响力等维度。",
          "knowledge_point": "潜力评估"},
         {"type": "subjective", "dimension": "learning", "difficulty": "expert", "score": 10,
          "stem": "请结合自身经历，说明你如何在一个陌生领域快速建立专业能力，并输出可复用的经验。",
          "options": [], "answer": "参考答案要点：（1）快速建立知识框架：找到领域权威资料与专家，画出知识地图；（2）边学边用：以真实任务驱动学习，快速试错；（3）建立反馈回路：主动寻求专家反馈，修正认知；（4）沉淀方法：形成可复用的学习路径与工具清单。",
          "analysis": "考察学习方法的系统性与可复用性，答案应体现具体行动而非泛泛而谈。",
          "knowledge_point": "学习方法论"},
     ]},
]


# ---------------------------------------------------------------------------
# 技能组件（Skills）
# ---------------------------------------------------------------------------
SKILLS: list[dict] = [
    {"code": "resume_parse", "name": "简历智能解析", "category": "ai",
     "description": "解析 PDF/Word/图片简历，标准化字段并生成结构化人才数据，支持查重与信息补全。",
     "impl_type": "builtin", "impl_ref": "app.ai.skills.resume_parse",
     "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}, "file_type": {"type": "string"}}},
     "output_schema": {"type": "object", "properties": {"name": {"type": "string"}, "skills": {"type": "array"}, "education": {"type": "string"}}},
     "trigger_types": ["manual", "event", "api"], "timeout_seconds": 120},
    {"code": "talent_profile", "name": "人才画像生成", "category": "ai",
     "description": "基于人才档案、测评结果、培训记录生成九维能力画像与发展建议。",
     "impl_type": "llm", "impl_ref": "prompt:talent_profile",
     "input_schema": {"type": "object", "properties": {"employee_id": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"dimensions": {"type": "object"}, "summary": {"type": "string"}}},
     "trigger_types": ["manual", "event"], "timeout_seconds": 90},
    {"code": "semantic_search", "name": "语义检索", "category": "ai",
     "description": "基于向量库的语义检索，支持人才、岗位、制度文档的混合召回与重排。",
     "impl_type": "builtin", "impl_ref": "app.ai.vectorstore.search",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"items": {"type": "array"}}},
     "trigger_types": ["manual", "api"], "timeout_seconds": 30},
    {"code": "talent_match", "name": "岗位人才匹配", "category": "ai",
     "description": "拆解岗位要求，执行硬性过滤与软性加权匹配，输出匹配分与可解释理由。",
     "impl_type": "builtin", "impl_ref": "app.ai.agents.matching",
     "input_schema": {"type": "object", "properties": {"requirement_id": {"type": "integer"}, "top_k": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"results": {"type": "array"}}},
     "trigger_types": ["manual", "event", "api"], "timeout_seconds": 180},
    {"code": "assessment_analyze", "name": "测评分析", "category": "ai",
     "description": "统计测评成绩，计算维度得分与短板，生成能力研判结论与提升建议。",
     "impl_type": "llm", "impl_ref": "prompt:assessment_report",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"report": {"type": "object"}}},
     "trigger_types": ["event", "api"], "timeout_seconds": 120},
    {"code": "train_plan", "name": "培训方案生成", "category": "ai",
     "description": "基于能力缺口与岗位模型，自动生成个性化学习计划并推送课程。",
     "impl_type": "llm", "impl_ref": "prompt:training_plan",
     "input_schema": {"type": "object", "properties": {"employee_id": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"plan": {"type": "object"}, "courses": {"type": "array"}}},
     "trigger_types": ["manual", "cron", "event"], "timeout_seconds": 120},
    {"code": "rag_qa", "name": "知识库问答", "category": "ai",
     "description": "基于企业知识库的检索增强问答，输出答案并附带引用溯源。",
     "impl_type": "builtin", "impl_ref": "app.ai.rag.answer",
     "input_schema": {"type": "object", "properties": {"question": {"type": "string"}, "kb_ids": {"type": "array"}}},
     "output_schema": {"type": "object", "properties": {"answer": {"type": "string"}, "citations": {"type": "array"}}},
     "trigger_types": ["manual", "api"], "timeout_seconds": 60},
    {"code": "nl2sql", "name": "自然语言查数", "category": "data",
     "description": "将自然语言问题转换为 ORM 查询，返回数据集并推荐图表类型。",
     "impl_type": "builtin", "impl_ref": "app.ai.nl2sql.run",
     "input_schema": {"type": "object", "properties": {"question": {"type": "string"}}},
     "output_schema": {"type": "object", "properties": {"rows": {"type": "array"}, "chart": {"type": "object"}}},
     "trigger_types": ["manual", "api"], "timeout_seconds": 60},
    {"code": "report_export", "name": "报表导出", "category": "data",
     "description": "将分析结果导出为 Excel/Word/PDF 报表，支持模板与图表嵌入。",
     "impl_type": "builtin", "impl_ref": "app.core.report.export",
     "input_schema": {"type": "object", "properties": {"biz_type": {"type": "string"}, "format": {"type": "string"}}},
     "output_schema": {"type": "object", "properties": {"file_path": {"type": "string"}}},
     "trigger_types": ["manual", "api"], "timeout_seconds": 300},
    {"code": "notify_push", "name": "消息推送", "category": "notify",
     "description": "站内信、邮件、短信多通道消息推送，支持模板与批量发送。",
     "impl_type": "builtin", "impl_ref": "app.core.notify.push",
     "input_schema": {"type": "object", "properties": {"user_ids": {"type": "array"}, "content": {"type": "string"}}},
     "output_schema": {"type": "object", "properties": {"sent": {"type": "integer"}}},
     "trigger_types": ["event", "cron", "api"], "timeout_seconds": 60},
    {"code": "data_export", "name": "数据导出", "category": "data",
     "description": "按权限范围导出人才、岗位、测评等业务数据，全程留痕审计。",
     "impl_type": "builtin", "impl_ref": "app.core.export.data",
     "input_schema": {"type": "object", "properties": {"entity": {"type": "string"}, "filters": {"type": "object"}}},
     "output_schema": {"type": "object", "properties": {"job_no": {"type": "string"}}},
     "trigger_types": ["manual", "api"], "timeout_seconds": 300},
    {"code": "perm_check", "name": "权限校验", "category": "system",
     "description": "校验当前用户对目标资源与数据范围的访问权限，输出判定结果与原因。",
     "impl_type": "builtin", "impl_ref": "app.core.security.has_perm",
     "input_schema": {"type": "object", "properties": {"perm": {"type": "string"}, "resource_id": {"type": "integer"}}},
     "output_schema": {"type": "object", "properties": {"allowed": {"type": "boolean"}}},
     "trigger_types": ["api"], "timeout_seconds": 10},
]


# ---------------------------------------------------------------------------
# 技能编排流程
# ---------------------------------------------------------------------------
SKILL_FLOWS: list[dict] = [
    {"code": "FLOW_RESUME_ONBOARD", "name": "简历解析入库全流程",
     "description": "上传简历 → 解析 → 查重 → 生成画像 → 生成标签 → 通知 HR，实现人才入库自动化。",
     "trigger_type": "event", "event_key": "resume.uploaded", "status": "enabled",
     "nodes": [
         {"node_key": "start", "node_type": "start", "name": "开始", "sort_order": 1},
         {"node_key": "parse", "node_type": "skill", "name": "简历解析", "skill_code": "resume_parse", "sort_order": 2,
          "position_x": 240, "position_y": 80},
         {"node_key": "check_dup", "node_type": "branch", "name": "是否重复", "sort_order": 3,
          "condition_json": {"field": "is_duplicated", "op": "eq", "value": True}, "position_x": 480, "position_y": 80},
         {"node_key": "profile", "node_type": "skill", "name": "生成画像", "skill_code": "talent_profile", "sort_order": 4,
          "position_x": 720, "position_y": 80},
         {"node_key": "notify", "node_type": "notify", "name": "通知HR", "skill_code": "notify_push", "sort_order": 5,
          "position_x": 960, "position_y": 80},
         {"node_key": "end", "node_type": "end", "name": "结束", "sort_order": 6, "position_x": 1200, "position_y": 80},
     ]},
    {"code": "FLOW_MONTHLY_TALENT_REVIEW", "name": "月度人才数据复盘",
     "description": "每月定时执行：统计人才指标 → 生成分析 → 导出报表 → 推送管理者。",
     "trigger_type": "cron", "cron_expr": "0 8 1 * *", "status": "enabled",
     "nodes": [
         {"node_key": "start", "node_type": "start", "name": "开始", "sort_order": 1},
         {"node_key": "query", "node_type": "skill", "name": "自然语言查数", "skill_code": "nl2sql", "sort_order": 2},
         {"node_key": "export", "node_type": "skill", "name": "导出报表", "skill_code": "report_export", "sort_order": 3},
         {"node_key": "push", "node_type": "skill", "name": "推送管理者", "skill_code": "notify_push", "sort_order": 4},
         {"node_key": "end", "node_type": "end", "name": "结束", "sort_order": 5},
     ]},
    {"code": "FLOW_GAP_TRAINING", "name": "能力缺口诊断与培训下发",
     "description": "测评完成触发：分析短板 → 生成培训计划 → 推送课程 → 提醒学习。",
     "trigger_type": "event", "event_key": "assessment.reported", "status": "enabled",
     "nodes": [
         {"node_key": "start", "node_type": "start", "name": "开始", "sort_order": 1},
         {"node_key": "analyze", "node_type": "skill", "name": "测评分析", "skill_code": "assessment_analyze", "sort_order": 2},
         {"node_key": "human", "node_type": "human", "name": "HR确认", "sort_order": 3},
         {"node_key": "plan", "node_type": "skill", "name": "生成培训计划", "skill_code": "train_plan", "sort_order": 4},
         {"node_key": "notify", "node_type": "skill", "name": "推送课程", "skill_code": "notify_push", "sort_order": 5},
         {"node_key": "end", "node_type": "end", "name": "结束", "sort_order": 6},
     ]},
]


# ---------------------------------------------------------------------------
# Prompt 模板
# ---------------------------------------------------------------------------
PROMPTS: list[dict] = [
    {"code": "resume_parse_v1", "name": "简历解析 Prompt", "scene": "resume_parse", "agent_type": "resume_parse",
     "version": "v1", "is_system": True,
     "variables": ["resume_text"],
     "content": """你是企业人才档案解析专家。请从以下简历文本中提取结构化信息，严格按 JSON 输出，不得编造。

【输出字段】
- name: 姓名
- gender: 性别（male/female/unknown）
- age: 年龄（数字，无法确定填 null）
- education: 最高学历（high_school/college/bachelor/master/doctor/other）
- school: 毕业院校
- major: 专业
- work_years: 工作年限（数字）
- skills: 技能列表（数组，最多 15 项）
- certificates: 证书列表（数组）
- work_history: 工作经历（数组，每项含 company/position/start/end）
- project_experience: 项目经历（数组，每项含 name/role/description）
- summary: 100 字以内的候选人概述

【约束】
1. 仅提取文本中明确出现的信息，缺失字段填 null 或空数组。
2. 技能名称统一为行业通用写法（如「大模型」而非「大语言模型技术」）。
3. 时间格式统一为 YYYY-MM。

【简历文本】
{resume_text}"""},
    {"code": "talent_profile_v1", "name": "人才画像生成 Prompt", "scene": "resume_parse", "agent_type": "resume_parse",
     "version": "v1", "is_system": True,
     "variables": ["employee_info", "assessment_scores", "training_records"],
     "content": """你是人才发展顾问。请基于以下人才数据，输出九维能力画像与研判结论。

【输出 JSON 字段】
- dimensions: 九维得分（professional/skill/management/communication/innovation/execution/learning/digital/ethics，0-100）
- overall_score: 综合得分（0-100）
- strengths: 优势项（数组，3-5 项，每项含 name/evidence）
- weaknesses: 短板项（数组，2-3 项，每项含 name/evidence）
- fit_positions: 适配岗位建议（数组，2-4 项）
- develop_suggestion: 发展建议（200 字以内）

【约束】
1. 得分必须有数据依据，不得凭空给出高分。
2. 优势与短板需引用具体证据（如测评得分、项目经历）。
3. 建议需可执行、可衡量。

【人才数据】
{employee_info}
【测评成绩】
{assessment_scores}
【培训记录】
{training_records}"""},
    {"code": "assessment_report_v1", "name": "测评报告生成 Prompt", "scene": "assessment", "agent_type": "assessment",
     "version": "v1", "is_system": True,
     "variables": ["employee_name", "position_name", "scores", "answers_summary"],
     "content": """你是人才测评专家。请基于以下测评数据生成能力研判报告。

【输出结构】
1. 综合结论：一句话概括被测人的整体表现。
2. 维度分析：逐维度说明得分、表现特征与可能原因。
3. 优势亮点：结合具体题目表现说明。
4. 短板不足：指出薄弱维度并分析成因。
5. 岗位适配度：评估与目标岗位的匹配程度及依据。
6. 提升建议：针对短板给出具体的培养方式与课程推荐。

【约束】
1. 所有结论必须有测评数据支撑，不得主观臆断。
2. 语气客观、专业，避免使用绝对化表述。
3. 涉及个体评价时保持尊重，聚焦能力而非人格。

【测评数据】
被测人：{employee_name}，目标岗位：{position_name}
维度得分：{scores}
作答情况：{answers_summary}"""},
    {"code": "matching_explain_v1", "name": "匹配原因解释 Prompt", "scene": "matching", "agent_type": "matching",
     "version": "v1", "is_system": True,
     "variables": ["requirement_info", "employee_info", "match_scores"],
     "content": """你是招聘专家。请解释该候选人与岗位的匹配情况。

【输出 JSON 字段】
- strengths: 匹配优势（数组，2-4 项，需引用候选人具体经历）
- gaps: 存在短板（数组，1-3 项）
- reason: 匹配原因综述（150 字以内）
- suggestion: 适配建议（是否需要面试、重点关注什么、可否培养）

【约束】
1. 仅基于提供的候选人信息判断，不得假设候选人具备未列出的能力。
2. 表述客观中立，避免歧视性语言。
3. 若硬性条件不满足，需明确指出。

【岗位信息】
{requirement_info}
【候选人信息】
{employee_info}
【匹配得分】
{match_scores}"""},
    {"code": "training_plan_v1", "name": "个性化培训方案 Prompt", "scene": "training", "agent_type": "training",
     "version": "v1", "is_system": True,
     "variables": ["employee_info", "gap_analysis", "available_courses"],
     "content": """你是企业培训发展专家。请为该员工制定个性化学习计划。

【输出 JSON 字段】
- gap_summary: 能力缺口小结（150 字以内）
- courses: 推荐课程（数组，每项含 course_code/title/reason/priority）
- schedule: 学习安排（数组，每项含 week/focus）
- milestones: 考核节点（数组，每项含 week/target）
- expected_outcome: 预期提升效果

【约束】
1. 课程必须从提供的课程清单中选择，不得虚构课程。
2. 学习周期建议为 4-8 周，符合在职学习节奏。
3. 优先补齐影响当前岗位绩效的短板。

【员工信息】
{employee_info}
【能力缺口】
{gap_analysis}
【可选课程】
{available_courses}"""},
    {"code": "rag_qa_v1", "name": "知识库问答 Prompt", "scene": "rag_qa", "agent_type": None,
     "version": "v1", "is_system": True,
     "variables": ["context", "question"],
     "content": """你是企业人才制度智能助手。请严格基于以下检索到的制度内容回答问题。

【回答要求】
1. 只能使用【参考资料】中的信息作答，不得使用外部知识或凭空推断。
2. 若参考资料不足以回答，请明确回复「根据现有制度文件，未找到相关规定，建议咨询人力资源部」，不得编造。
3. 引用具体条款时，标注出处（文档名称 + 条款号）。
4. 回答结构清晰，涉及流程的用有序列表说明。
5. 语气专业、友好，使用敬语。

【参考资料】
{context}

【用户问题】
{question}"""},
    {"code": "nl2sql_v1", "name": "自然语言查数 Prompt", "scene": "nl2sql", "agent_type": "decision",
     "version": "v1", "is_system": True,
     "variables": ["question", "schema_info", "user_scope"],
     "content": """你是数据分析专家。请将自然语言问题转换为结构化查询意图。

【输出 JSON 字段】
- intent: 查询意图（aggregate/trend/compare/distribution/detail）
- metrics: 指标列表
- dimensions: 维度列表
- filters: 过滤条件（对象）
- time_range: 时间范围（如 2026-01 至 2026-12）
- chart_type: 推荐图表（bar/line/pie/radar/table）
- explanation: 查询说明（100 字以内）

【约束】
1. 只能查询 schema 中存在的表与字段，不得臆造。
2. 必须遵守用户的数据权限范围：{user_scope}
3. 涉及个人敏感信息时自动脱敏。

【可用数据结构】
{schema_info}

【用户问题】
{question}"""},
    {"code": "data_insight_v1", "name": "数据解读 Prompt", "scene": "decision", "agent_type": "decision",
     "version": "v1", "is_system": True,
     "variables": ["question", "query_result"],
     "content": """你是企业人才数据分析顾问。请基于查询结果输出分析与建议。

【输出结构】
1. 数据概览：用 2-3 句话概括核心数据。
2. 关键发现：列出 3-5 条有价值的发现（含数据支撑）。
3. 异常提示：指出可能存在的异常或风险点。
4. 决策建议：针对发现给出可执行的建议（3-5 条）。
5. 汇报话术：一段可直接用于汇报的总结（150 字以内）。

【约束】
1. 所有结论必须基于查询结果数据，不得引入外部数据。
2. 百分比变化需说明对比基准。
3. 建议需具体可执行，避免空泛表述。

【用户问题】
{question}

【查询结果】
{query_result}"""},
]


# ---------------------------------------------------------------------------
# 模型配置
# ---------------------------------------------------------------------------
MODEL_CONFIGS: list[dict] = [
    {"code": "deepseek_chat", "name": "DeepSeek Chat（默认对话模型）", "provider": "deepseek",
     "model_name": "deepseek-chat", "base_url": "https://api.deepseek.com/v1", "model_type": "chat",
     "capability": "strong", "api_key_env": "LLM_API_KEY", "temperature": 0.3, "max_tokens": 4096,
     "timeout_seconds": 60, "max_retries": 2, "fallback_code": "local_heuristic",
     "weight": 100, "priority": 10, "input_price": 0.001, "output_price": 0.002, "is_default": True},
    {"code": "qwen_plus", "name": "通义千问 Plus（备用对话模型）", "provider": "qwen",
     "model_name": "qwen-plus", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "model_type": "chat", "capability": "standard", "api_key_env": "QWEN_API_KEY",
     "temperature": 0.3, "max_tokens": 2048, "timeout_seconds": 60, "max_retries": 1,
     "fallback_code": "local_heuristic", "weight": 80, "priority": 20,
     "input_price": 0.0008, "output_price": 0.002, "is_default": False},
    {"code": "local_heuristic", "name": "本地启发式推理（零依赖降级）", "provider": "local",
     "model_name": "heuristic-v1", "base_url": None, "model_type": "chat", "capability": "fast",
     "api_key_env": None, "temperature": 0.0, "max_tokens": 2048, "timeout_seconds": 10,
     "max_retries": 0, "fallback_code": None, "weight": 10, "priority": 99,
     "input_price": 0.0, "output_price": 0.0, "is_default": False},
    {"code": "text_embedding", "name": "通义文本向量（text-embedding-v3）", "provider": "qwen",
     "model_name": "text-embedding-v3",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "model_type": "embedding", "capability": "standard", "api_key_env": "EMBEDDING_API_KEY",
     "temperature": 0.0, "max_tokens": 8191, "timeout_seconds": 30, "max_retries": 2,
     "fallback_code": "local_hash_embedding", "weight": 100, "priority": 10,
     "input_price": 0.0005, "output_price": 0.0, "is_default": True},
    {"code": "gte_rerank", "name": "通义文本精排（gte-rerank-v2）", "provider": "qwen",
     "model_name": "gte-rerank-v2",
     "base_url": "https://dashscope.aliyuncs.com",
     "model_type": "rerank", "capability": "standard", "api_key_env": "RERANK_API_KEY",
     "temperature": 0.0, "max_tokens": 0, "timeout_seconds": 30, "max_retries": 2,
     "fallback_code": None, "weight": 100, "priority": 10,
     "input_price": 0.0008, "output_price": 0.0, "is_default": True},
    {"code": "local_hash_embedding", "name": "本地哈希语义向量（零依赖降级）", "provider": "local",
     "model_name": "hash-embedding-512", "base_url": None, "model_type": "embedding",
     "capability": "fast", "api_key_env": None, "temperature": 0.0, "max_tokens": 0,
     "timeout_seconds": 5, "max_retries": 0, "fallback_code": None, "weight": 10,
     "priority": 99, "input_price": 0.0, "output_price": 0.0, "is_default": False},
]


# ---------------------------------------------------------------------------
# Dify 应用
# ---------------------------------------------------------------------------
DIFY_APPS: list[dict] = [
    {"code": "app_talent_qa", "name": "人才制度智能问答", "app_type": "chatbot", "mode": "chat",
     "description": "基于企业制度知识库的智能问答助手，支持引用溯源，面向全员自助咨询。",
     "agent_type": None, "icon": "message", "publish_version": "1.0.0",
     "config_json": {"opening_statement": "您好，我是人才制度智能助手，可以为您解答考勤、假期、绩效、培训、薪酬等制度问题。",
                     "suggested_questions": ["年休假如何计算？", "绩效等级如何划分？", "培训学分要求是多少？"]}},
    {"code": "app_resume_agent", "name": "简历解析 Agent", "app_type": "agent", "mode": "chat",
     "description": "自动解析多格式简历，标准化字段、生成画像与标签，支持批量入库与查重。",
     "agent_type": "resume_parse", "icon": "robot", "publish_version": "1.0.0",
     "config_json": {"batch_size": 20, "enable_dedup": True, "enable_profile": True}},
    {"code": "app_match_agent", "name": "岗位人才匹配 Agent", "app_type": "workflow", "mode": "workflow",
     "description": "解析岗位需求，执行双向向量匹配与硬性条件过滤，输出可解释的匹配结果。",
     "agent_type": "matching", "icon": "swap", "publish_version": "1.0.0",
     "config_json": {"top_k": 20, "hard_filter": True, "explain": True}},
    {"code": "app_data_analyst", "name": "人才数据决策助手", "app_type": "text2sql", "mode": "chat",
     "description": "自然语言问数，自动生成查询、图表与数据解读，一键导出分析报告。",
     "agent_type": "decision", "icon": "chart", "publish_version": "1.0.0",
     "config_json": {"max_rows": 1000, "auto_chart": True, "auto_insight": True}},
    {"code": "app_training_agent", "name": "智能培训赋能 Agent", "app_type": "workflow", "mode": "workflow",
     "description": "基于能力缺口生成个性化学习计划，推送课程并跟踪学习进度与考核结果。",
     "agent_type": "training", "icon": "book", "publish_version": "1.0.0",
     "config_json": {"plan_weeks": 6, "auto_remind": True}},
]


# ---------------------------------------------------------------------------
# 系统配置
# ---------------------------------------------------------------------------
SYSTEM_CONFIGS: list[dict] = [
    {"key": "system.name", "value": "AI 数字化人才智能平台", "type": "string",
     "group": "general", "name": "系统名称", "is_public": True, "sort": 1},
    {"key": "system.short_name", "value": "人才智能平台", "type": "string",
     "group": "general", "name": "系统简称", "is_public": True, "sort": 2},
    {"key": "system.copyright", "value": "华智科技集团有限公司", "type": "string",
     "group": "general", "name": "版权信息", "is_public": True, "sort": 3},
    {"key": "ai.llm.default_model", "value": "deepseek_chat", "type": "string",
     "group": "ai", "name": "默认对话模型", "is_public": False, "sort": 10},
    {"key": "ai.rag.top_k", "value": "5", "type": "int",
     "group": "ai", "name": "RAG 默认召回条数", "is_public": False, "sort": 11},
    {"key": "ai.rag.score_threshold", "value": "0.25", "type": "float",
     "group": "ai", "name": "RAG 召回分数阈值", "is_public": False, "sort": 12},
    {"key": "ai.rag.rerank", "value": "true", "type": "bool",
     "group": "ai", "name": "是否开启重排", "is_public": False, "sort": 13},
    {"key": "ai.agent.max_retries", "value": "2", "type": "int",
     "group": "ai", "name": "Agent 最大重试次数", "is_public": False, "sort": 14},
    {"key": "ai.agent.human_approval", "value": "true", "type": "bool",
     "group": "ai", "name": "关键节点人工介入", "is_public": False, "sort": 15},
    {"key": "security.login_max_fail", "value": "5", "type": "int",
     "group": "security", "name": "登录失败锁定阈值", "is_public": False, "sort": 20},
    {"key": "security.session_timeout", "value": "720", "type": "int",
     "group": "security", "name": "会话超时（分钟）", "is_public": False, "sort": 21},
    {"key": "security.password_min_length", "value": "8", "type": "int",
     "group": "security", "name": "密码最小长度", "is_public": True, "sort": 22},
    {"key": "security.mask_sensitive", "value": "true", "type": "bool",
     "group": "security", "name": "敏感字段脱敏", "is_public": False, "sort": 23},
    {"key": "notify.channel", "value": "internal,email", "type": "string",
     "group": "notify", "name": "默认通知渠道", "is_public": False, "sort": 30},
    {"key": "notify.daily_remind_time", "value": "09:00", "type": "string",
     "group": "notify", "name": "每日提醒时间", "is_public": False, "sort": 31},
    {"key": "feature.nl2sql", "value": "true", "type": "bool",
     "group": "feature", "name": "开启自然语言查数", "is_public": True, "sort": 40},
    {"key": "feature.rag_qa", "value": "true", "type": "bool",
     "group": "feature", "name": "开启知识库问答", "is_public": True, "sort": 41},
    {"key": "feature.dify", "value": "true", "type": "bool",
     "group": "feature", "name": "开启 Dify 中台", "is_public": True, "sort": 42},
    {"key": "feature.mobile", "value": "true", "type": "bool",
     "group": "feature", "name": "开启移动端适配", "is_public": True, "sort": 43},
    {"key": "storage.upload_max_mb", "value": "20", "type": "int",
     "group": "storage", "name": "上传文件大小上限（MB）", "is_public": True, "sort": 50},
]


__all__ = [
    "DEPARTMENTS",
    "POSITIONS",
    "TALENT_TAGS",
    "EMPLOYEES",
    "COURSES",
    "ASSESSMENTS",
    "SKILLS",
    "SKILL_FLOWS",
    "PROMPTS",
    "MODEL_CONFIGS",
    "DIFY_APPS",
    "SYSTEM_CONFIGS",
]
