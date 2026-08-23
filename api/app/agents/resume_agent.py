"""Resume Agent：将简历文本解析为结构化求职画像。LLM 优先，规则引擎 fallback。"""
import logging
import re
from datetime import date

from app.agents.llm import llm_service

logger = logging.getLogger(__name__)

# 常见技能词表（规则引擎用）
COMMON_SKILLS = [
    "Java", "Spring", "Spring Boot", "Spring Cloud", "MyBatis", "MySQL", "Redis",
    "Python", "Django", "Flask", "FastAPI", "Go", "Golang", "Vue.js", "React",
    "JavaScript", "TypeScript", "HTML", "CSS", "Linux", "Docker", "Kubernetes",
    "Git", "Maven", "Gradle", "RabbitMQ", "Kafka", "Elasticsearch", "MongoDB",
    "PostgreSQL", "Oracle", "SQL", "Hadoop", "Spark", "Hive", "Flink",
    "TensorFlow", "PyTorch", "机器学习", "深度学习", "NLP", "C++", "C#",
    "PHP", "Tableau", "Excel", "Selenium", "Appium", "JUnit", "JMeter",
    "Nginx", "消息队列", "微服务", "分布式", "大数据", "数据分析",
]


class ResumeAgent:
    """简历解析 Agent。"""

    def parse(self, raw_text: str, user_id: int | None = None) -> dict:
        text = raw_text or ""
        if not text.strip():
            return {"status": "EMPTY", "profile": None}
        if llm_service.is_available(user_id):
            result = self._llm_parse(text, user_id)
            if result:
                result["source"] = "LLM"
                return {"status": "SUCCESS", "profile": result}
        profile = self._rule_parse(text)
        profile["source"] = "RULE"
        return {"status": "SUCCESS", "profile": profile}

    @staticmethod
    def _parse_prompt() -> str:
        return (
            "你是简历解析助手。请从下面的简历文本中提取结构化信息，只输出 JSON，不要任何其他内容。\n"
            "输出格式：\n"
            "{\n"
            '  "name": "姓名", "title": "求职意向职位", "phone": "电话", "email": "邮箱",\n'
            '  "city": "所在城市", "years_of_experience": 整数, "education_level": "博士/硕士/本科/大专",\n'
            '  "school": "毕业学校", "major": "专业", "summary": "30-60字个人简介",\n'
            '  "skills": [{"name": "技能名", "level": "beginner/intermediate/advanced/expert", "years": 整数}],\n'
            '  "experiences": [{"type": "education/work/project/certificate/award/other",\n'
            '    "school_or_company": "学校或公司名", "degree": "学历(教育)", "major": "专业(教育)",\n'
            '    "title": "职位或项目名", "start_date": "YYYY-MM", "end_date": "YYYY-MM 或 null",\n'
            '    "description": "描述"}]\n'
            "}\n"
            "注意：简历中不存在的信息填 null 或空数组，不要编造。\n\n"
        )

    def _llm_parse(self, text: str, user_id: int | None = None) -> dict | None:
        prompt = self._parse_prompt() + f"简历文本：\n{text[:6000]}"
        data = llm_service.chat_json([{"role": "user", "content": prompt}], user_id=user_id)
        if not data:
            return None
        return self._validate_llm_output(data)

    def parse_image(
        self, file_path: str, mime_type: str, user_id: int | None = None
    ) -> dict:
        """解析图片简历：视觉大模型优先，OCR 兜底。"""
        # 1) 视觉模型优先
        if llm_service.supports_vision(user_id):
            data = self._llm_parse_image(file_path, mime_type, user_id)
            if data:
                data["source"] = "LLM"
                return {"status": "SUCCESS", "profile": data}

        # 2) OCR 兜底
        from app.services.resume_parse_service import ocr_extract_image

        text = (ocr_extract_image(file_path) or "").strip()
        if text:
            return self.parse(text, user_id)
        return {
            "status": "FAILED",
            "profile": None,
            "message": "图片解析失败：未启用视觉模型，且本机未安装可用的 OCR 引擎。"
            "请在“模型服务”中配置支持图片输入的视觉模型（如 gpt-4o、claude、gemini 等）。",
        }

    def _llm_parse_image(
        self, file_path: str, mime_type: str, user_id: int | None = None
    ) -> dict | None:
        import base64
        from pathlib import Path

        path = Path(file_path)
        if not path.exists():
            return None
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        data_url = f"data:{mime_type};base64,{b64}"
        prompt = self._parse_prompt() + "请查看下方图片中的简历内容并提取结构化信息。"
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ]
        data = llm_service.chat_json(messages, user_id=user_id)
        if not data:
            return None
        return self._validate_llm_output(data)

    def suggest_improvements(
        self, profile_data: dict, user_id: int | None = None
    ) -> dict | None:
        """生成简历修改建议（LLM）。返回 {suggestions: [...]}，无 LLM 时返回 None。"""
        if not llm_service.is_available(user_id):
            return None
        prompt = (
            "你是资深职业规划师和简历优化专家。请基于候选人画像给出可执行的简历优化建议，只输出 JSON：\n"
            '{"summary_suggestion": "个人简介改写建议(80字内)", '
            '"skills_suggestion": "技能补强建议(80字内)", '
            '"experience_suggestions": ["经历描述优化建议1(60字内)", "建议2"], '
            '"highlight_points": ["可在简历中突出的亮点1", "亮点2"]}\n\n'
            f"候选人画像：{self._compact(profile_data)}"
        )
        data = llm_service.chat_json([{"role": "user", "content": prompt}], user_id=user_id)
        if not data:
            return None
        data.setdefault("summary_suggestion", "")
        data.setdefault("skills_suggestion", "")
        data.setdefault("experience_suggestions", [])
        data.setdefault("highlight_points", [])
        return data

    def gap_analysis(
        self, profile_data: dict, job_data: dict, user_id: int | None = None
    ) -> dict | None:
        """JD-简历 Gap Analysis：对比岗位要求与候选人画像，找出技能缺口和表达问题。

        参考 AI简历优化思路.pdf 的 V1 方案：不直接改简历，而是告诉用户差距在哪。
        """
        if not llm_service.is_available(user_id):
            return None
        prompt = (
            "你是招聘匹配分析专家。请对比候选人简历画像与岗位 JD，做 Gap Analysis，只输出 JSON：\n"
            "{\n"
            '  "match_score": 整数0-100表示整体匹配度,\n'
            '  "matched_skills": ["候选人已具备且岗位要求的技能"],\n'
            '  "missing_skills": ["岗位要求但候选人简历未体现的技能"],\n'
            '  "experience_gaps": ["经历方面的差距描述(60字内)"],\n'
            '  "expression_issues": ["简历表达方面的问题,如缺少量化指标/描述过于笼统等(60字内)"],\n'
            '  "top_suggestions": ["最值得修改的3个地方,按优先级排序(80字内)"],\n'
            '  "evidence_questions": [{"skill": "技能名", "question": "你是否使用过该技术?具体场景是什么?"}]\n'
            "}\n"
            "注意：不要编造候选人没有的经历。matched_skills 和 missing_skills 要基于实际内容判断。\n\n"
            f"候选人画像：{self._compact(profile_data)}\n\n"
            f"岗位信息：{self._compact(job_data)}"
        )
        data = llm_service.chat_json([{"role": "user", "content": prompt}], user_id=user_id)
        if not data:
            return None
        data.setdefault("matched_skills", [])
        data.setdefault("missing_skills", [])
        data.setdefault("experience_gaps", [])
        data.setdefault("expression_issues", [])
        data.setdefault("top_suggestions", [])
        data.setdefault("evidence_questions", [])
        return data

    @staticmethod
    def _compact(data: dict) -> str:
        import json

        try:
            return json.dumps(data, ensure_ascii=False, default=str)[:1500]
        except (TypeError, ValueError):
            return str(data)[:1500]

    def _validate_llm_output(self, data: dict) -> dict | None:
        if not isinstance(data.get("name"), str) and not isinstance(data.get("title"), str):
            return None
        data.setdefault("skills", [])
        data.setdefault("experiences", [])
        for exp in data["experiences"]:
            if not isinstance(exp, dict):
                continue
            if not exp.get("type"):
                exp["type"] = "other"
        return data

    # ---- 规则引擎 fallback ----
    def _rule_parse(self, text: str) -> dict:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        phone = self._find_phone(text)
        email = self._find_email(text)
        name = self._find_name(text, lines)
        school = self._find_school(text)
        skills = self._find_skills(text)
        title = self._find_label(text, ("求职意向", "应聘职位", "目标职位", "期望职位"))
        city = self._find_label(text, ("所在城市", "现居地", "居住地"))
        major = self._find_label(text, ("专业", "所学专业"))
        summary = self._find_label(text, ("个人简介", "个人概述", "自我评价"))
        return {
            "name": name,
            "title": title,
            "phone": phone,
            "email": email,
            "city": city,
            "years_of_experience": self._find_years(text),
            "education_level": self._find_education(text),
            "school": school,
            "major": major,
            "summary": summary,
            "skills": [{"name": s, "level": None, "years": None} for s in skills[:12]],
            "experiences": [],
        }

    @staticmethod
    def _find_phone(text: str) -> str | None:
        m = re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", text)
        if m:
            return m.group(0)
        m = re.search(r"\d{3,4}-\d{7,8}", text)
        return m.group(0) if m else None

    @staticmethod
    def _find_email(text: str) -> str | None:
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
        return m.group(0) if m else None

    @staticmethod
    def _find_name(text: str, lines: list[str]) -> str | None:
        for pattern in [r"姓名[：:\s]*([\u4e00-\u9fa5]{2,4})", r"([\u4e00-\u9fa5]{2,3})\s*[\u4e00-\u9fa5]{0,4}(简历|求职)"]:
            m = re.search(pattern, text)
            if m:
                return m.group(1)
        if lines and re.search(r"[\u4e00-\u9fa5]{2,4}", lines[0]) and len(lines[0]) <= 12:
            return lines[0]
        return None

    @staticmethod
    def _find_school(text: str) -> str | None:
        m = re.search(r"[\u4e00-\u9fa5]{2,15}(大学|学院)", text)
        return m.group(0) if m else None

    @staticmethod
    def _find_label(text: str, labels: tuple[str, ...]) -> str | None:
        """提取“字段：值”格式，兼容 PDF/DOCX 常见的中英文冒号。"""
        label_pattern = "|".join(re.escape(label) for label in labels)
        match = re.search(rf"(?:{label_pattern})\s*[：:]\s*([^\n|]{1,80})", text, re.IGNORECASE)
        if not match:
            return None
        value = re.sub(r"\s+", " ", match.group(1)).strip(" ：:|·")
        return value or None

    @staticmethod
    def _find_skills(text: str) -> list[str]:
        found = []
        lowered = text.lower()
        for skill in COMMON_SKILLS:
            if len(skill) <= 1:
                continue
            pattern = skill.lower().replace("+", r"\+").replace(".", r"\.").replace("#", r"\#")
            if re.search(rf"(?<![a-zA-Z0-9]){pattern}(?![a-zA-Z0-9])", lowered):
                found.append(skill)
        # 按技能在原文本中出现顺序排序
        found.sort(key=lambda s: lowered.find(s.lower()))
        return found

    @staticmethod
    def _find_years(text: str) -> int | None:
        m = re.search(r"(\d+)\s*年(以上)?(工作经验|开发经验|后端经验|从业经验)", text)
        if m:
            return int(m.group(1))
        return None

    @staticmethod
    def _find_education(text: str) -> str | None:
        for level in ("博士", "硕士", "本科", "大专", "中专"):
            if level in text:
                return level
        return None


resume_agent = ResumeAgent()
