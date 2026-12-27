"""关键面试点抽取效果抽查（只读生产库，不改数据）"""
import json
import sqlite3
import sys
from types import SimpleNamespace

sys.path.insert(0, "backend")

from app.services import bars_service, interview_service  # noqa: E402

DB = "C:/Users/shaoj/AppData/Local/LocalAIRecruit/data/recruit.db"
COLS_R = ["id", "file_name", "raw_text", "name", "skills", "experience_years", "education",
          "major", "industry", "expected_salary", "expected_location", "company_history",
          "certificates", "match_score", "grade", "jd_id"]
COLS_J = ["id", "title", "text", "tags", "min_education", "min_years", "required_major",
          "required_certificates", "target_industry", "salary_range", "work_location",
          "weight_hard", "weight_skill", "weight_industry", "weight_stability",
          "weight_salary_location"]


def rows(cols, table, where=""):
    c = sqlite3.connect(DB)
    sql = f"select {','.join(cols)} from {table} {where}"
    return [SimpleNamespace(**dict(zip(cols, r))) for r in c.execute(sql)]


def main():
    jds = {j.id: j for j in rows(COLS_J, "jds")}
    names = sys.argv[1:] or ["刘欣", "张先生"]
    for r in rows(COLS_R, "resumes"):
        if r.name not in names:
            continue
        jd = jds.get(r.jd_id) or jds[1]
        bars = bars_service.compute(jd, r, semantic=0.7, engine="rule")
        g = interview_service.build_guide(r, jd, bars)
        print("=" * 70)
        print(f"{r.name} × {jd.title} | {g['counts']}")
        print("HEAD:", g["headline"], "|", g["readiness"])
        for k in g["keypoints"]:
            print(f"\n[{k['id']}] {k['kind_label']} · {k['title']}  gap={k['gap']} p={k['priority']}")
            print("  JD :", k["jd_basis"][:90] or "—")
            print("  简历:", k["resume_basis"][:90] or "—")
            print("  问 :", k["ask"][:100])
            print("  追 :", " / ".join(k["probe"]))
            print("  好 :", k["good"])
            print("  险 :", k["risk"])


if __name__ == "__main__":
    main()
