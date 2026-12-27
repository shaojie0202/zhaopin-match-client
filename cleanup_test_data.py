"""交付前清理测试数据（测试简历 + 测试数据库）。

用法：python cleanup_test_data.py
执行后简历库为空，可开始录入真实数据。
数据目录结构会保留，不会删除 data 目录本身。
"""
from pathlib import Path

DATA = Path(__file__).parent / "backend" / "data"
RESUMES = DATA / "resumes"

removed = []

# 1. 删除测试生成的 docx 文件
for f in DATA.glob("*.docx"):
    f.unlink()
    removed.append(str(f.relative_to(DATA.parent.parent)))

# 2. 删除 resumes 子目录下的文件（保留目录）
if RESUMES.exists():
    for f in RESUMES.iterdir():
        if f.is_file():
            f.unlink()
            removed.append(str(f.relative_to(DATA.parent.parent)))

# 3. 删除测试数据库（下次启动自动重建空库）
db = DATA / "recruit.db"
if db.exists():
    db.unlink()
    removed.append(str(db.relative_to(DATA.parent.parent)))

print(f"已清理 {len(removed)} 个测试文件：")
for r in removed:
    print(f"  - {r}")
print("\n数据目录已清空，启动服务后将自动创建空数据库。")
