-- ============================================================
-- 本地AI招聘助手（LocalAI Recruit）数据库设计
-- 数据库：SQLite
-- 版本：V1.0
-- 日期：2026-12-03
-- ============================================================

-- 简历表
CREATE TABLE IF NOT EXISTS resumes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT 1,                -- 预留多用户扩展，V1.0 固定为 1
    file_name VARCHAR(255) NOT NULL,           -- 原始文件名
    file_path VARCHAR(500) NOT NULL,           -- 本地存储路径
    file_hash VARCHAR(64),                    -- 文件 SHA256，用于完全重复检测
    raw_text TEXT,                            -- 抽取的原始文本
    name VARCHAR(100),                        -- 姓名（LLM 抽取）
    phone VARCHAR(50),                        -- 手机号
    email VARCHAR(100),                       -- 邮箱
    skills TEXT,                              -- 技能列表（JSON 数组）
    experience_years INTEGER,                 -- 工作年限
    education VARCHAR(50),                    -- 学历
    summary TEXT,                             -- 个人简介/摘要
    parse_status VARCHAR(20) DEFAULT 'pending',-- pending/success/failed
    parse_method VARCHAR(20),                 -- text/pdf_ocr/docx
    duplicate_status VARCHAR(20) DEFAULT 'normal', -- normal/exact_dup/suspect/discarded
    tags TEXT,                                -- 标签（JSON 数组）
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_resumes_user ON resumes(user_id);
CREATE INDEX IF NOT EXISTS idx_resumes_phone ON resumes(phone);
CREATE INDEX IF NOT EXISTS idx_resumes_email ON resumes(email);
CREATE INDEX IF NOT EXISTS idx_resumes_hash ON resumes(file_hash);
CREATE INDEX IF NOT EXISTS idx_resumes_dup_status ON resumes(duplicate_status);

-- JD 表
CREATE TABLE IF NOT EXISTS jds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT 1,                -- 预留多用户扩展
    title VARCHAR(200) NOT NULL,              -- 岗位标题
    text TEXT NOT NULL,                       -- 岗位描述全文
    requirements TEXT,                        -- 任职要求（结构化提取，可选）
    tags TEXT,                                -- 标签（JSON 数组）
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_jds_user ON jds(user_id);

-- 匹配结果表
CREATE TABLE IF NOT EXISTS match_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id VARCHAR(50) NOT NULL,             -- 任务ID
    user_id INTEGER DEFAULT 1,
    match_type VARCHAR(20) NOT NULL,          -- jd / similar
    jd_id INTEGER,                            -- JD 匹配时
    source_resume_id INTEGER,                 -- 简历匹配时
    target_resume_id INTEGER NOT NULL,        -- 目标简历
    score REAL NOT NULL,                      -- 匹配分数/相似度 0-100
    reason TEXT,                              -- 匹配理由（LLM 生成）
    matched_skills TEXT,                      -- 命中技能（JSON 数组）
    rank INTEGER,                             -- 排名
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_match_task ON match_results(task_id);
CREATE INDEX IF NOT EXISTS idx_match_jd ON match_results(jd_id);
CREATE INDEX IF NOT EXISTS idx_match_source ON match_results(source_resume_id);

-- 去重分组表
CREATE TABLE IF NOT EXISTS duplicate_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT 1,
    group_type VARCHAR(20) NOT NULL,          -- exact / suspect
    status VARCHAR(20) DEFAULT 'pending',     -- pending / confirmed / dismissed
    keep_resume_id INTEGER,                   -- 人工确认保留的简历ID
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    confirmed_at DATETIME
);

CREATE INDEX IF NOT EXISTS idx_dupgroup_status ON duplicate_groups(status);

-- 去重分组-简历关联表
CREATE TABLE IF NOT EXISTS duplicate_group_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    resume_id INTEGER NOT NULL,
    similarity REAL,                          -- 相似度
    match_field VARCHAR(50),                  -- 疑似同人的匹配字段（phone/email/name）
    FOREIGN KEY (group_id) REFERENCES duplicate_groups(id)
);

CREATE INDEX IF NOT EXISTS idx_dupitem_group ON duplicate_group_items(group_id);

-- 任务表（V1.0 内存为主，此表用于持久化记录，可选）
CREATE TABLE IF NOT EXISTS tasks (
    task_id VARCHAR(50) PRIMARY KEY,
    user_id INTEGER DEFAULT 1,
    type VARCHAR(30) NOT NULL,                -- import / match_jd / match_similar / dedupe
    status VARCHAR(20) DEFAULT 'pending',     -- pending/running/completed/failed
    progress INTEGER DEFAULT 0,               -- 0-100
    message VARCHAR(255),                     -- 当前步骤文字
    params TEXT,                              -- 任务参数（JSON）
    result_summary TEXT,                      -- 结果摘要（JSON）
    error_message TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

-- 操作日志表（可追溯）
CREATE TABLE IF NOT EXISTS operation_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT 1,
    action VARCHAR(50) NOT NULL,              -- import/delete/confirm_dedupe/match/export
    target_type VARCHAR(50),                  -- resume/jd/group
    target_id INTEGER,
    detail TEXT,                              -- JSON 详情
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- 预留：多用户扩展（V1.0 不启用）
-- CREATE TABLE IF NOT EXISTS users (
--     id INTEGER PRIMARY KEY AUTOINCREMENT,
--     username VARCHAR(100) UNIQUE NOT NULL,
--     password_hash VARCHAR(255) NOT NULL,
--     role VARCHAR(20) DEFAULT 'user',
--     created_at DATETIME DEFAULT CURRENT_TIMESTAMP
-- );
-- ============================================================
