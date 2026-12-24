# PolyGate v0.4 数据扩充说明

更新：2026-11-10。

| 数据集合 | 扩充后数量 |
|---|---:|
| 学生 / 个人选课窗口 | 各 50 |
| 专业 | 30 |
| 课程 / 开课记录 | 各 40 |
| 班组 | 50 |
| 标准计划项 / 个人修读计划 | 40 / 45 |
| 正式注册 / 活动候补 | 40 / 30 |
| 修读尝试 / 要求完成记录 | 71 / 30 |

`student_id` 采用用户提供的学号形式：两位入学年份、六位序号、小写 `d`，例如 `24200000d`。序号在本 fixture 中唯一；年份前缀与 `cohort_year` 一致。50 名学生覆盖 2023–2026 入学年份。`netid` 在本 fixture 中与学号一致，权限仍由服务端的学籍、专业和学位字段决定。姓名为合成人物，邮件地址仅使用 `example.invalid`。

专业名称参考 [PolyU 2026/27 本科专业目录](https://www.polyu.edu.hk/geo/docdrive/Info_sheet_2627.pdf)、[Computing 本科课程页面](https://www.polyu.edu.hk/comp/study/ug-programmes/scheme-in-computing-and-ai/curriculum/)、[MSc in Information Technology](https://www.polyu.edu.hk/comp/study/taught-postgraduate-programme/mscit/curriculum/?sc_lang=en) 和 [Computing 研究学位页面](https://www.polyu.edu.hk/comp/study/research-postgraduate-programme/phd-and-mphil-in-computing/)。课程代码、名称与学分参考 [COMP 课程目录](https://www.polyu.edu.hk/comp/study/subject-offerings/)、[DSAI 培养课程表](https://www.polyu.edu.hk/dsai/study/ug/current-student/bsc-scheme-in-data-science-and-artificial-intelligence/curriculum/) 和 [CAR 课程库](https://www.polyu.edu.hk/cus/GURSubjects/CAR.php)。逐课程及逐专业的来源索引见 `MOCK_DATA_SOURCES_v0.4.json`。

这些公开目录用于名称及课程事实参考。开课学期、专业与课程的关系、可抵要求、先修关系、个人成绩、批准、课表、教室、容量及选课窗口均是本地模拟配置，不代表 PolyU 实际安排，也不是完整毕业审核数据。`mock-2025` 为沿用的模拟培养/标签版本标识，不是学校的正式培养方案编号。CAR 分类选取官方库中的标签，适用专业和年份范围仍为模拟。

配置类集合保持合理数量：学期 3、策略 4、标签 3、课程池 1、培养要求 29。购物车、预览、提交、开发会话、幂等结果和补位任务由操作产生，初始保持为空；不会为凑数量生成互相矛盾的交易。71 条修读尝试来自 40 条进行中注册、原有 1 条通过记录和新增 30 条通过记录。

保留的主场景：`24200000d` 初始正式学分 6；注册 `APSS1A07` 后变为 9；候补 `APSS1A08` 后仍为 9，最终补位后为 12。`APSS1A07` 的 `COMP1011` 先修关系专用于测试，属于合成配置。候补队首为 `24200001d`，占位学生为 `24200002d`；研究生身份为 `26200003d`、`25200004d`、`24200005d`。

2026-11-10 再次复核修正：`APSS1BN12`、`APSS1BN14`、`AMA1D04` 为 N/D 类，在主学生的模拟要求中仅映射到 `req-free`，不计入 `req-car`（CAR-A）。其他专业的通用 CAR 模拟要求保持独立映射。修复已落实到数据生成器，避免重建后再次出现。

仓库中的唯一数据源位于 [app/data](../app/data/)；修改后需重启 FastAPI 服务，执行 `python -m pytest -q` 校验主要数据约束及注册流程。
