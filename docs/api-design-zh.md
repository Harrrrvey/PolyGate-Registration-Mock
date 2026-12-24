# PolyGate Mock 数据、API 与调用工作流总览 v0.4

更新日期：2026-11-10。本文合并 v0.2/v0.3 的设计；配套服务 已实现 39 个业务及控制操作，并提供浏览器评审台。当前 seed 已扩充，专业名称、课程代码和名称参考 PolyU 官方目录；业务配置与个人记录仍为合成。

配套：[完整合成数据](../app/data/MOCK_DATA_v0.4.json) · [带中文 description 的 JSON Schema](../app/data/MOCK_DATA_SCHEMA_v0.4.json)。文末逐字段字典覆盖全部存储模型及嵌套对象；API 专用输入/派生字段另外列出。

## 1. 数据组织与口径

```text
学生 Student ── 专业 Programme ── 培养要求 Requirement
  │                   └─标准学期计划 StandardPlanItem
  ├─个人开放窗口 Window / 学分规则 Policy
  ├─个人计划 PersonalPlan ── PlanItem ── 获批调整 Adjustment
  ├─既往/当前修读 Attempt ── 正式要求抵扣 Fulfilment
  └─购物车 Cart ── Preview ── Submission
                           ├─ Registration（完整教学组合）
                           └─ Waitlist ── 补位任务 ── Registration + Notification

课程 Subject ── 标签 Tag / 课程池 Pool
  └─本期开课 Offering（专业资格及可抵要求）
     └─班组 Group（组容量）
        └─Component（LEC/TUT/LAB 容量）─ Meeting（教学周与时段）
```

JSON 顶层集合如下。数组为空表示该场景尚未发生对应动作，不表示没有设计该模型。

| 顶层变量 | 模型 | 意义 |
|---|---|---|
| `scenario` | Scenario | 场景配置 |
| `semesters` | Semester[] | 学期 |
| `students` | Student[] | 学生 |
| `programmes` | Programme[] | 专业 |
| `policies` | Policy[] | 选课规则 |
| `personal_windows` | Window[] | 个人选课窗口 |
| `tag_definitions` | Tag[] | 课程标签定义 |
| `subject_pools` | Pool[] | 课程池 |
| `subjects` | Subject[] | 课程主数据 |
| `curriculum_requirements` | Requirement[] | 培养要求 |
| `offerings` | Offering[] | 当期开课与资格映射 |
| `subject_groups` | Group[] | 班组及组件 |
| `standard_plan_items` | StandardPlanItem[] | 专业标准计划项 |
| `personal_study_plans` | PersonalPlan[] | 个人修读计划 |
| `study_plan_adjustments` | Adjustment[] | 个人计划变更 |
| `academic_attempts` | Attempt[] | 实际修读尝试 |
| `requirement_fulfilments` | Fulfilment[] | 要求完成记录 |
| `registrations` | Registration[] | 正式注册记录 |
| `waitlist_entries` | Waitlist[] | 候补记录 |
| `carts` | Cart[] | 购物车 |
| `previews` | Preview[] | 预览记录（含退选等） |
| `submissions` | Submission[] | 选课提交结果 |
| `notifications` | Notification[] | 模拟邮件/通知 |
| `events` | Event[] | 审计/变更事件 |
| `idempotency_records` | Idempotency[] | 幂等结果（内部） |
| `mock_sessions` | Session[] | 开发会话（内部，可选） |
| `top_up_runs` | TopUpRun[] | 补位任务执行记录（内部） |

统一口径：

- 唯一活动学期为 `2026-27-sem2`；另两个学期只提供历史/移课上下文，不能注册未来班别。
- 默认只有 CAR 可手动注册；CORE 是只读已注册背景，参与学分/课表计算。Free Elective 是个人毕业用途，不是同一课程的第二份注册类别。
- 标签、专业开放资格、本人可抵要求分别保存；不能凭“有 CAR 标签”放行所有身份。
- 名额、候补排位、已选/候补总学分、剩余要求都由有效记录计算，不在 seed 中保存可漂移的重复计数。
- 注册数按 `status=REGISTERED`，候补按 `status=WAITLISTED` 统计；LEC+TUT 是同一门课，只计一次学分。
- 个人计划、注册状态、成绩和要求抵扣互相独立。获批≠已注册；已注册≠已通过；已通过或有效免修才可确认相应抵扣。
- 当前 fixture 含 50 名学生、30 个专业、40 门课程和 50 个班组，不是完整专业课程表/毕业审核。研究生身份用于窗口及权限拒绝测试，尚无完整研究生课程目录。
- 专业名称、课号、课程名称和学分参考 PolyU 官方目录；所有身份、培养要求、先修关系、开课学期、资格映射、名额及课表为模拟配置。21/9 的规则来源见此前审阅稿；研究生示例首轮 6 学分限制是虚构配置。来源和范围见 [数据扩充说明](data-zh.md) 与 [来源索引](../app/data/MOCK_DATA_SOURCES_v0.4.json)。

## 2. 本份 seed 实际包含什么

全量规模：学生 50、专业 30、课程 40、开课 40、班组 50、个人窗口 50、标准计划项 40、个人计划 45、正式注册 40、候补 30、修读尝试 71、要求完成记录 30。学号采用 `YY + 六位序号 + d`，如 `24200000d`，年份前缀与 `cohort_year` 一致；NetID 在本 fixture 中与学号相同。以下保留原有主场景，可独立复现选课与补位流程。

| 对象 | ID/设置 | 初始事实 |
|---|---|---|
| 主学生 | 24200000d；NetID 24200000d | 本科；prog-ug；窗口 10:00 开始 |
| 当前业务时间 | 2027-01-04 10:30 +08:00 | 主学生可选；下一补位轮 11:00 |
| Master | 26200003d | 11:00 才开放，当前不能提交 |
| MPhil / PhD | 25200004d / 24200005d | 09:00 开放，但不因此获得本科 CAR 资格 |
| 本科候补队首 | 24200001d | 已候补 APSS1A08，初始第 1 位 |
| 本科占位学生 | 24200002d | 已注册 APSS1A08，持有 reg-holder |
| 主学生预选课 | reg-core：COMP1010 | 周一 09:00–10:50，3 学分 |
| 主学生提前课 | reg-advance：COMP2021 | adj-001 批准从未来移至当前，3 学分 |
| 可成功添加 | APSS1A07 | 组有 2 位；一 LEC＋四 TUT 候选 |
| 可复现时间冲突 | car1-tut1 | 周一 09:30，与 reg-core 冲突 |
| 无冲突 TUT | car1-tut2 | 周三 11:00，供成功路径选择 |
| 可进入候补 | APSS1A08 | 组容量 1，24200002d 已占满；只有 LEC 组件 |
| 先修已完成 | attempt-prior：COMP1011 | 主学生上学期 PASSED，允许申请 APSS1A07 |

主学生初始正式学分 = 3+3=6，候补学分 = 0。新增 APSS1A07 成功后正式学分=9；再候补 APSS1A08 后正式仍为9、候补为3；最终补位成功后正式=12、候补=0。

## 3. 当前全部 API

缩写：`S=/api/v1/semesters/{semester_id}`。身份来自 Bearer 沙箱会话，普通请求不允许覆盖 student_id。所有业务读取只返回当前主体授权的数据；资源不属于本人按 404 处理。

**v0.4.1 分组演示（2026-12-24）**

评审台可通过 `?group=1` 至 `?group=32` 选择独立场景。全部 39 个操作支持可选请求头 `X-Demo-Group`。同组登录、学生请求、健康检查和运维请求应使用相同编号。省略该头或填 0 沿用默认共享场景。演示组号与课程的 `group_id` 含义不同，前者选择数据副本，后者选择具体教学班。组号公开，学生会话和运维权限仍按原有规则校验。

每个副本各有一个满额的 `APSS1A08`，队列、时钟、预览、会话及重置相互独立。开启模拟登录且未配置运维令牌时，编号组退选有候补的班组后约 15 秒自动推进至本组下一补位轮。默认场景和配置了运维令牌的实例保留手动控制。详见[分组演示步骤](usage-zh.md#分组演示满额候补)。

### 3.1 学生/Agent 核心接口（27 个）

| 编号 | 方法与路径 | 作用 | 关键输入 | 结果/副作用 |
|---|---|---|---|---|
| A01 | GET `/api/v1/me` | 识别本人学籍、专业及培养版本 | Bearer 会话 | Student + Programme 摘要；只读 |
| A02 | GET `/api/v1/semesters` | 列出唯一活动学期 | 无 | 仅 ACTIVE 学期；其他学期只在计划上下文出现；只读 |
| A03 | GET `S/registration-context` | 计算个人时间和动作/学分限制 | semester_id | phase、personal_opens_at、closes_at、capabilities、credit_limits、scope；只读 |
| A04 | GET `S/curriculum-requirements` | 比较标准要求与本人有效计划 | semester_id | standard_plan、effective_plan_for_me、required/completed/remaining_credits、plan_version；只读 |
| A05 | GET `/api/v1/me/study-plan` | 查看个人有效计划 | semester_id；include_history=false | PersonalPlan；按 target_semester 筛选，可选历史；只读 |
| A06 | GET `/api/v1/me/study-plan-adjustments` | 列出个人移课批准记录 | 可选 approval_status | Adjustment 列表；只读 |
| A07 | GET `/api/v1/me/study-plan-adjustments/{adjustment_id}` | 查看单次变更依据及落实结果 | adjustment_id | Adjustment + 对应 PlanItem；只读 |
| A08 | GET `S/subject-options` | 搜索本人可选课及说明用途 | q、requirement_type、requirement_id、tag_type、tag_code、eligible_only、limit、cursor | Subject + tags + eligibility_for_me；items/next_cursor；只读 |
| A09 | GET `S/subjects/{subject_code}` | 查看课程详情和本人资格 | subject_code | Subject + Offering + 本人适用性；只读 |
| A10 | GET `S/subjects/{subject_code}/groups` | 查看课程班组及名额 | subject_code | Group 摘要及派生名额；只读 |
| A11 | GET `S/subject-groups/{group_id}` | 查看全部 LEC/TUT 候选及组合 | group_id | Group + components + selection_rules + allowed_combinations；只读 |
| A12 | GET `S/registrations` | 查看已有正式注册和可选历史 | status=REGISTERED（默认）；可选 DROPPED | Registration 列表及课程详情；只读 |
| A13 | GET `S/timetable` | 查看正式课表 | include_waitlisted=false | 已注册的 Meeting；候补叠加层明确标为非正式；只读 |
| A14 | GET `S/waitlist-entries` | 查看本人候补 | status=WAITLISTED（默认）；可选历史状态 | Waitlist + queue_position + next_processing_at；只读 |
| A15 | GET `/api/v1/waitlist-entries/{entry_id}` | 追踪单个候补及补位结果 | entry_id | Waitlist + queue_position；成功后关联 Registration；只读 |
| A16 | GET `/api/v1/notifications` | 查看模拟邮件 | 可选 read、limit、cursor | Notification 列表；只读 |
| A17 | GET `S/cart` | 读取本人当前购物车 | semester_id | Cart；不存在时返回空视图，不在 GET 中创建记录；只读 |
| A18 | POST `S/cart/items` | 加入完整课程组合 | subject_code、group_id、component_ids、on_full | 201 CartItem + cart_version；草稿写入 |
| A19 | PATCH `S/cart/items/{item_id}` | 改草稿组件或满额策略 | component_ids 和/或 on_full；expected_cart_version | 200 更新 CartItem + cart_version；草稿写入 |
| A20 | DELETE `S/cart/items/{item_id}` | 移除草稿课程 | expected_cart_version | 204 无正文；草稿写入 |
| A21 | POST `S/cart/previews` | 检查全车并生成确认摘要 | cart_version | 200 Preview + 预计学分和阻断原因；保存预览 |
| A22 | POST `S/cart/submissions` | 用户确认后注册/候补 | preview_id、cart_version、user_confirmed=true；幂等键 | 201 Submission；成功原子更新选课/候补/购物车版本；模拟业务写入 |
| A23 | GET `/api/v1/registration-submissions/{submission_id}` | 查询确认结果及参考号 | submission_id | Submission + 当前关联资源链接；只读 |
| A24 | POST `/api/v1/registrations/{registration_id}/drop-previews` | 检查退选权限和影响 | registration_id | 200 Preview(action=DROP)；保存预览 |
| A25 | POST `/api/v1/registrations/{registration_id}/drops` | 确认退选并释放名额 | preview_id、user_confirmed=true；幂等键 | 201 result=DROPPED + registration_id + credit_projection；模拟业务写入 |
| A26 | POST `/api/v1/waitlist-entries/{entry_id}/cancellation-previews` | 预览失去排位及学分影响 | entry_id | 200 Preview(action=CANCEL_WAITLIST)；保存预览 |
| A27 | POST `/api/v1/waitlist-entries/{entry_id}/cancellations` | 确认取消候补 | preview_id、user_confirmed=true；幂等键 | 201 result=CANCELLED + entry_id + credit_projection；模拟业务写入 |

### 3.2 可选扩展（6 个）

| 编号 | 方法与路径 | 作用 | 关键输入 | 结果/副作用 |
|---|---|---|---|---|
| X01 | GET `/api/v1/subject-tag-definitions` | 查看合成标签与体系版本 | 可选 taxonomy_version | Tag 列表；只读 |
| X02 | POST `/api/v1/registrations/{registration_id}/component-change-previews` | 检查已注册课程换班 | group_id、component_ids | 200 Preview(action=CHANGE_COMPONENT)；凭据绑定所请求的目标组合；保存预览 |
| X03 | POST `/api/v1/registrations/{registration_id}/component-changes` | 确认原子换班 | preview_id、user_confirmed=true；幂等键 | 201 更新 Registration；失败保留旧组合；模拟业务写入 |
| X04 | PATCH `/api/v1/notifications/{notification_id}` | 标为已读 | read=true | 200 Notification；通知状态写入 |
| X05 | POST `/api/v1/dev/mock-sessions` | 本地合成身份登录，默认关闭 | student_id | 201 access_token、expires_at；内部只存 token_hash；开发会话写入 |
| X06 | DELETE `/api/v1/dev/mock-sessions/current` | 撤销当前开发会话 | 当前 Bearer | 204 无正文；开发会话写入 |

### 3.3 健康及内部控制（6 个）

| 编号 | 方法与路径 | 作用 | 关键输入 | 结果/副作用 |
|---|---|---|---|---|
| I01 | GET `/health/live` | 检查进程存活 | 无 | 200 status；健康检查 |
| I02 | GET `/health/ready` | 检查依赖可用 | 无 | 200 ready / 503 not ready；健康检查 |
| I03 | POST `/internal/mock-scenarios/{scenario_id}/reset` | 重置隔离的合成场景 | scenario_id；expected_generation；幂等键 | 200 场景重置结果及新 generation；内部控制写入 |
| I04 | POST `/internal/mock-clock/advances` | 推进模拟时间并执行到期任务 | to_business_time；幂等键 | 200 新业务时间 + 到期 TopUpRun ID；内部控制写入 |
| I05 | POST `/internal/waitlist-top-up-runs` | 运行一次候补补位 | semester_id；幂等键 | 201 TopUpRun；内部控制写入 |
| I06 | POST `/internal/study-plan-adjustments` | 可选受控导入/应用合成批准 | Adjustment；expected_plan_version；幂等键 | 201 Adjustment + 新 PersonalPlan.version；可选系办模拟写入 |

健康检查通常供平台探测，其他 internal 接口需要测试/运维或 department-mock 独立权限，不放入参赛 Agent 工具列表。开发登录默认关闭；正式比赛使用团队发放凭据。FastAPI 自带 `GET /docs` 与 `GET /openapi.json` 是接口文档入口，不计入上述 39 个业务/控制端点。旧 v0.1 的 /health、registration-checks 等路径属于旧原型，不是另加的一套当前设计端点。

当前返回约定：GET/预览 200；创建草稿/提交/命令结果 201；PATCH 200；DELETE 草稿/会话 204（无 JSON 正文）；内部 reset/推进时钟 200。拒绝使用 401/403/404/409/422/429；ready 不可用为 503。具体响应模型应在实施时完整纳入 OpenAPI。

### 3.4 API 专用字段字典

存储模型字段见第 6 节。下列字段只出现在查询、请求头或响应投影，不额外作为 seed 真值。

| 变量 | 类型 | 含义 |
|---|---|---|
| Authorization | HTTP header | Bearer 合成/沙箱会话；服务器映射身份 |
| Idempotency-Key | HTTP header | 正式写命令重试键；作用域包含 scenario_id/generation/主体/动作/目标 |
| X-Request-ID / request_id | string | 请求追踪 ID；客户端可传，服务端校验后生成/回传 |
| q | string | 课号或名称关键词 |
| requirement_type / requirement_id | string | 过滤培养要求类型/具体要求 |
| tag_type / tag_code / taxonomy_version | string | 按标签分类、代码、版本过滤 |
| eligible_only | boolean | 默认 true，仅显示本人符合静态资格且范围内的课程；当前未到时段另行表达 |
| limit / cursor / next_cursor | integer / string|null | 有上限的分页大小、游标、下一页游标 |
| include_history | boolean | 是否包含移课、完成等历史；默认 false |
| include_waitlisted | boolean | 课表是否叠加候补；不能将其作为正式选课 |
| status / approval_status | enum | 列表状态筛选；枚举来自对应模型 |
| read | boolean | 通知读状态筛选或 PATCH 标记已读 |
| expected_cart_version | integer | PATCH/DELETE 草稿时校验的版本 |
| cart_version | integer | 草稿响应中的版本；预览/提交必须与之匹配 |
| user_confirmed | boolean | 正式写请求显式 true；只是客户端声明，用户确认发生在 Agent 会话中 |
| expected_plan_version | integer | 应用移课/批准前的个人计划版本 |
| expected_generation | integer | reset 前的场景代次，避免误重置新场景 |
| to_business_time | date-time | 推进到的模拟时间；普通 Agent 不能设置 |
| access_token | string | 开发登录临时返回的合成令牌；seed 不放真实可用令牌 |
| personal_opens_at / closes_at / phase | date-time / enum | 解析当前学生窗口得到的最早时间、结束时间及阶段 |
| can_submit_now | boolean | 现在是否处在允许正式提交的窗口，不等于课程有位 |
| capabilities | object | browse/edit_cart/register/drop/cancel_waitlist/change_component 六个 boolean 动作开关 |
| credit_limits | object | Policy 限制＋下述本人累计值；不写死所有身份同一规则 |
| registered_credits / waitlisted_credits | number | 本人有效注册/活动候补课程学分总和 |
| remaining_registered_credits / remaining_waitlist_credits | number | 对应上限扣除当前累计后可用余额 |
| phase_extra_credit_used | number | 按 Policy 的阶段口径累计，本例仅统计该窗口学生手动注册的新增学分 |
| completed_credits / remaining_credits | number | 从有效 Fulfilment 聚合/扣除要求后得到；进行中注册不计已完成 |
| standard_plan / effective_plan_for_me | object | 专业标准安排/叠加个人批准与结果后的安排视图 |
| scope | object | 含 enabled_registration_categories，表示本部署可手动操作范围 |
| plan_version | integer | 此响应涉及的个人计划版本；不要与 scenario 目录修订号混淆 |
| tags | Tag[] | subject.tag_ids 对应的完整展示定义 |
| eligibility_for_me | object | 本人专属资格解释视图 |
| programme_allowed / academic_career_allowed / academically_eligible / can_register | boolean | 分别表示专业允许、身份允许、静态资格通过、当前允许尝试提交；can_register 不保留名额 |
| eligible_requirement_ids | string[] | 匹配专业/版本后可抵要求候选，不代表已经抵扣 |
| blockers | Blocker[] | 本次资格/确认的阻断原因 |
| enrolled / available_seats | integer | 分别为有效占位数及 max(capacity-enrolled,0)，组/组件各自计算 |
| waitlist_count / waitlist_available | integer | 班组活动候补数/剩余队列容量 |
| queue_position | integer|null | 同组活动队列按 joined_at、entry_id 的 1 起始位置；成功/取消后 null |
| next_processing_at | date-time | 下一次计划补位时间；沿用场景 next_top_up_at |
| result | enum | 单次退选/取消命令的 DROPPED/CANCELLED 等结果；不是成绩 |
| success / data | boolean / object或array | 成功信封标志与业务返回对象 |
| error.code / message | string | 稳定错误码和可读原因 |
| error.details | object或array | 该错误的结构化上下文；按错误模型定义，不承诺任意固定结构 |
| error.retryable / next_action | boolean / string | 能否立即自动重试及下一步建议 |
| meta.mock / rule_version / business_time | boolean / string / date-time | Mock 标识、规则版本和业务时间；另含 request_id |
| ready / generation | boolean / integer | 健康依赖状态/场景 reset 后返回的新代次 |

统一成功信封为 `{success:true,data:...,meta:{request_id,mock:true,rule_version,business_time}}`。统一失败信封为 `{success:false,error:{code,message,details,retryable,next_action},meta:...}`。204 是无正文例外。

## 4. 完整工作流与 API 调用

以下是按本 seed 推演的请求与预期变化，不是已运行 v0.4 服务的调用日志。每次使用返回的真实 ID；文中新建 ID 只是确定性演示代号。

### 4.1 初始化、身份与已有课程

1. 测试人员调用 I03 重置场景，或在本地装载 JSON；清除旧会话、预览、幂等结果，generation 递增。参赛学生不调用 reset。
2. 使用沙箱凭据；本地可选 X05：`POST /api/v1/dev/mock-sessions {"student_id":"24200000d"}`，取得合成令牌。后续全部学生请求携带该 Bearer。
3. A01 `GET /api/v1/me`：UG/BACHELOR、prog-ug、mock-2025。
4. A02 `GET /api/v1/semesters`：唯一可选学期 2026-27-sem2。
5. A03 `GET S/registration-context`：10:30 已超过个人10:00；正式6学分，候补0，规则上限21/9。
6. A04/A05/A06：读取专业要求、个人计划和批准；pi-advance 目标为当前，原学期为未来；adj-001 已应用。
7. A12/A13：已有 reg-core、reg-advance 共6学分及相应课表。无需学生再次确认预选课。

若换 26200003d 凭据，同样读取身份后，其10:30时的 can_submit_now=false，正式提交返回 REGISTRATION_NOT_OPEN；即使到11:00，也不能仅凭研究生身份选 UG CAR。

### 4.2 搜索、选组合并成功注册

| 步骤 | API | 请求/结果 |
|---|---|---|
| 搜索 | A08 GET S/subject-options?q=APSS1A07 | 返回本人可选课程、CAR标签与 CAR/Free Elective 候选用途 |
| 详情 | A09 GET S/subjects/APSS1A07 | 3学分；先修 COMP1011 已通过 |
| 查组 | A10 GET S/subjects/APSS1A07/groups | grp-APSS1A07 尚有2位 |
| 选组件 | A11 GET S/subject-groups/grp-APSS1A07 | 一 LEC 与四 TUT；tut1 冲突，不选 |
| 加草稿 | A18 POST S/cart/items | 请求见下；返回 item-car1 和 cart_version=1 |
| 预览 | A21 POST S/cart/previews | {"cart_version":1} → preview-car1；expected_outcome=REGISTERED；正式6→9，候补0→0 |
| 人工确认 | 无新增API | Agent 展示课名、LEC/TUT、时间、学分、预计结果，取得用户确认 |
| 提交 | A22 POST S/cart/submissions | preview-car1、cart_version=1、user_confirmed=true；附幂等键 submit-car1 |
| 验证 | A23、A12、A13 | 查询结果/列表/课表，正式学分9；两个组件同时注册 |

A18 请求：

```json
{
  "subject_code": "APSS1A07",
  "group_id": "grp-APSS1A07",
  "component_ids": ["car1-lec", "car1-tut2"],
  "on_full": "WAITLIST_IF_AVAILABLE"
}
```

A22 请求：

```json
{"preview_id":"preview-car1","cart_version":1,"user_confirmed":true}
```

成功响应 data 示例：

```json
{
  "submission_id":"submission-car1",
  "student_id":"24200000d",
  "semester_id":"2026-27-sem2",
  "preview_id":"preview-car1",
  "reference_number":"MOCK-0001",
  "status":"COMMITTED",
  "results":[{"item_id":"item-car1","outcome":"REGISTERED","registration_id":"reg-car1","waitlist_entry_id":null}],
  "created_at":"2027-01-04T10:31:00+08:00"
}
```

这里10:31为流程推进后的合成时间。成功提交后移除已消费草稿项、递增 cart.version（例如变2）；新请求不能继续使用旧版本1。新增 Attempt=IN_PROGRESS；仅注册不创建已完成 Fulfilment。

### 4.3 满额课程进入候补

1. A08–A11 查询 APSS1A08：只有 car2-lec；组容量1，reg-holder占满，候补wait-ahead为第1。
2. A18 新增 `{subject_code:"APSS1A08",group_id:"grp-APSS1A08",component_ids:["car2-lec"],on_full:"WAITLIST_IF_AVAILABLE"}`；用服务返回的最新 cart_version。
3. A21 预览：预计 WAITLISTED，正式学分9保持不变，候补0→3。用户同意等待后 A22 提交。
4. 返回 `wait-main`；A14/A15 查询时为 WAITLISTED，queue_position=2。
5. 不产生正式课表记录，也不发“成功注册”邮件。购物车编辑和单纯查位都不占名额。

### 4.4 排位前进、释放名额、自动补位与邮件

| 步骤 | 谁调用 | API/动作 | 主学生结果 |
|---|---|---|---|
| 队首取消 | 24200001d 的独立模拟会话 | A26 预览 wait-ahead，再 A27 确认取消 | A15 查询 wait-main 第2→第1；尚未注册 |
| 占位者退选 | 24200002d 的独立模拟会话 | A24 预览 reg-holder，再 A25 确认退选 | 释放1位；仍是 WAITLISTED，等待下一任务 |
| 补位轮执行 | 内部调度器/测试人员 | 到11:00触发；可 I04 推进时间，或 I05 手动触发一轮 | 重检学分/资格/组件/课表后才注册 |
| 状态提交 | 后端事务 | wait-main→ENROLLED；创建 reg-car2 与 Attempt；创建通知 | 正式9→12，候补3→0，queue_position=null |
| 查看结果 | 24200000d | A15、A12、A13、A16 | 正式课表新增；模拟邮件 WAITLIST_ENROLLED |

I04 已执行到期任务时，无需再 I05 重跑同一轮。即使任务重试也不能重复注册或通知。若队首不合格，本轮跳过并记 last_blockers，不把排到第1视为必然成功。通知投递失败不撤销已成功注册，单独重试通知。

### 4.5 提前/延后修读

当前 seed 已有获批提前示例：std-advance 原为未来，个人 pi-advance 目标为当前；adj-001 获批并应用，reg-advance 为系办模拟代注册。

- 学生用 A05/A06/A07 只读查询；不能自己 PATCH 目标学期或标记 APPROVED。
- 如演示新变更，由 fixture 或受控 I06 导入批准；先校验 expected_plan_version 和批准范围，再更新目标学期及相关记录，写 Event。
- 仅调整计划的批准不创建 Registration；本 seed 的 reg-advance 是额外给定的合成代注册事实。
- 后续生成未来学期待修/预选时，pi-advance 不再产生第二份待修或注册；原记录保留历史。
- 当前 Attempt 仍 IN_PROGRESS，不算完成。通过后登记 PASSED 和相应 Fulfilment，未来学期不再显示待修；若退选/未通过则 NEEDS_REPLAN，不能永久隐藏。
- 延后同理：从当前个人应修安排移至目标学期；已有预选课的取消/保留必须由批准操作明确落实并保留历史；不删除全校课程或标准培养方案。
- 批准变更导致旧预览过期；学生重新 A21 获取新预览后才能 A22。

### 4.6 失败、修改、重试及可选换班

- 未到时段：A03 提示开放时间；提交拒绝，不改任何选课。
- 专业不允许/超范围：即使直接 A18 提交课号也拒绝。
- 错选两个TUT、漏LEC或选别组组件：422 COMPONENT_SELECTION_INVALID；不占位。
- 时间冲突：car1-tut1 与 core-lec 重叠；校验返回具体组件，A19改为tut2，再A21。
- 删除草稿：A20，只移除草稿。撤销真实注册必须A24→确认→A25。
- 超学分、候补满或候补禁用：预览展示阻断，正式提交409；不部分注册。
- 预览后名额、个人计划或草稿改变：PREVIEW_STALE；重新预览、重新取得用户确认，不擅自从注册改为候补。
- 网络超时：同幂等键同参数重试A22返回原结果；若已知submission_id，用A23查询。状态未知时不能换新键盲目再注册。
- 候补换组合：A26→A27取消，回到A18→A21→A22重新排队。不能直接改Waitlist保留排位。
- 正式课程换组件（若启用）：X02请求新组合，用户确认后X03；失败保留旧组合。Preview保存requested_group_id/component_ids，不能让确认时另换组合。

整车提交采用 Mock 原子策略：每项允许已预览的 REGISTERED 或 WAITLISTED 混合结果，任一阻断/类别变化则整单不写入。先修/同修依最终正式注册集合校验，候补不算同修已注册。

## 5. 审阅时应检查的数据约束

1. 外键均存在；同一学生同一课程不能同时有有效 Registration 与活动 Waitlist（明确重修例外另建Attempt）。
2. 组/每个组件的有效占位数均不超过capacity；一个组合的组件全部成功或全部不成功。
3. 候补按joined_at、entry_id排序，非活动记录排位为null；不保存“第0位=已选”的特殊值。
4. 个人PlanItem只有一个有效target_semester；批准来源与学生、学期、版本一致，不重复生成预选。
5. Fulfilment只关联PASSED/有效EXEMPTED；不能对IN_PROGRESS或候补计毕业完成。
6. 确认凭据绑定身份、场景代次、动作、目标及预览的组合；不能跨人/跨动作复用。
7. 所有学生写动作重新校验权限；internal控制接口不提供给学生。
8. API响应中可显示动态排名/名额/学分，但seed不另存其真值；资格投影必须使用当前有效个人规则。

## 6. 全部存储字段与嵌套对象字典

类型：str=字符串；int=非负整数；num=非负数值；bool=布尔；time=带时区ISO8601时间；date=YYYY-MM-DD；[]为数组；?表示可为null。@名称引用下列模型。斜杠分隔为枚举。JSON Schema为封闭对象，要求列出的字段都存在；可空字段显式为null。API创建请求可以只提交该端点需要的字段，不要求客户端提交整条存储记录。

### 6.1 场景配置（Scenario）

| 字段 | 类型 | 意义 |
|---|---|---|
| `scenario_id` | str | 固定场景 ID；不同队伍/测试应隔离 |
| `rule_version` | str | Mock 规则版本 |
| `active_semester_id` | str | 唯一可注册学期 ID |
| `business_time` | time | 可控模拟业务时间，不依赖电脑当前日期 |
| `timezone` | str | 课表和选课窗口时区 |
| `enabled_registration_categories` | str[] | 允许手动选课的分类代码；本样例仅 CAR |
| `preview_ttl_seconds` | int | 预览有效秒数，不代表保留名额 |
| `top_up_interval_minutes` | int | 模拟候补补位间隔分钟 |
| `next_top_up_at` | time | 下一次补位业务时间 |
| `plan_version` | int | 本场景计划数据修订号；个人计划另有版本 |
| `generation` | int | 场景重置代次；重置后递增，防止旧幂等键/会话跨轮污染 |

### 6.2 学期（Semester）

| 字段 | 类型 | 意义 |
|---|---|---|
| `semester_id` | str | 学期 ID |
| `name` | str | 学期展示名 |
| `access_mode` | ACTIVE/CONTEXT_ONLY | ACTIVE 可操作；CONTEXT_ONLY 仅历史/计划背景 |
| `teaching_start` | date | 教学开始日 |
| `teaching_end` | date | 教学结束日 |

### 6.3 学生（Student）

| 字段 | 类型 | 意义 |
|---|---|---|
| `student_id` | str | 合成学号：两位入学年份 + 六位唯一序号 + d，例如 24200000d |
| `netid` | str | 模拟 NetID，本 fixture 与学号一致；权限仍由服务端学籍字段决定 |
| `display_name` | str | 合成姓名 |
| `academic_career` | UG/TPG/RPG | 本科/授课式研究生/研究式研究生 |
| `award_level` | BACHELOR/MASTER/MPHIL/PHD | 学位层级 |
| `programme_id` | str | 所属专业 ID |
| `curriculum_version` | str | 适用培养方案版本 |
| `cohort_year` | int | 入学年份 |
| `study_year` | int | 在读年级 |
| `attendance_mode` | FULL_TIME/PART_TIME/MIXED_MODE | 修读模式 |
| `is_final_year` | bool | 是否毕业年级 |
| `status` | ACTIVE/SUSPENDED | Mock 学籍有效状态 |
| `email` | str | 仅 example.invalid 的模拟收件地址 |

### 6.4 专业（Programme）

| 字段 | 类型 | 意义 |
|---|---|---|
| `programme_id` | str | 专业 ID |
| `name` | str | 参考 PolyU 官方目录的专业/学位名称；培养配置为模拟 |
| `curriculum_version` | str | 方案版本 |
| `policy_id` | str | 学分/选课规则 ID |

### 6.5 选课规则（Policy）

| 字段 | 类型 | 意义 |
|---|---|---|
| `policy_id` | str | 规则 ID |
| `max_registered_credits` | num | 当前适用学期正式注册学分上限 |
| `max_waitlist_credits` | num | 活动候补总学分上限 |
| `phase_extra_credit_limit` | num? | 首轮额外新增学分上限；null 表示未设限制 |
| `phase_extra_credit_basis` | str | 额外学分的计数口径；本例 MANUAL_REGISTERED_IN_PHASE |
| `allow_browse_before_open` | bool | 未到个人时间是否允许浏览（Mock 选择） |
| `allow_cart_before_open` | bool | 未到个人时间是否允许编辑草稿（Mock 选择） |
| `preassigned_drop_requires_approval` | bool | 预选课退选是否需要特定批准 |
| `source` | str | 规则来源，区分官网规则与合成配置 |

### 6.6 个人选课窗口（Window）

| 字段 | 类型 | 意义 |
|---|---|---|
| `window_id` | str | 窗口 ID |
| `student_id` | str | 所属学生 |
| `semester_id` | str | 学期 |
| `phase` | SUBJECT_REGISTRATION/ADJUSTMENT/ADD_DROP | 选课阶段 |
| `opens_at` | time | 个人最早操作时间（包含） |
| `closes_at` | time | 窗口结束时间（不包含）；统一使用左闭右开 |
| `allowed_actions` | str[] | 允许 REGISTER/DROP/CANCEL_WAITLIST/CHANGE_COMPONENT 等动作 |

### 6.7 课程标签定义（Tag）

| 字段 | 类型 | 意义 |
|---|---|---|
| `tag_id` | str | 标签 ID |
| `type` | str | 如 CAR_CLUSTER 或 READING_WRITING |
| `code` | str | 该分类体系中的代码，例如 A |
| `display_name` | str | 原始/可读标签名 |
| `taxonomy_version` | str | 分类体系版本，不把 CAR 代码跨版本混用 |
| `applicable_careers` | str[] | 标签解释适用身份，不等于注册授权 |
| `applicable_programme_ids` | str[] | 标签适用专业；空数组表示不限定专业 |
| `cohort_from` | int? | 适用入学年下界；null 不限 |
| `cohort_to` | int? | 适用入学年上界；null 不限 |
| `effective_from` | date | 标签生效日 |
| `effective_to` | date? | 失效日；null 无固定失效日 |
| `source` | str | 标签来源，本样例均合成 |

### 6.8 课程池（Pool）

| 字段 | 类型 | 意义 |
|---|---|---|
| `pool_id` | str | 课程池 ID |
| `name` | str | 合成池名，不冒称官方完整课程池 |
| `curriculum_version` | str | 适用培养版本 |

### 6.9 课程主数据（Subject）

| 字段 | 类型 | 意义 |
|---|---|---|
| `subject_code` | str | 课程唯一代码 |
| `title` | str | 课程名称 |
| `credits` | num | 课程学分；组件不重复计学分 |
| `credit_type` | ACADEMIC/TRAINING | 学术或训练学分类型 |
| `level` | int | 课程级别 |
| `department` | str | 开课部门名称 |
| `tag_ids` | str[] | 课程标签 ID 列表 |
| `pool_ids` | str[] | 所属课程池 ID 列表 |
| `prerequisite_codes` | str[] | 需先通过的课程代码；本 Mock 简化为全部满足 |
| `corequisite_codes` | str[] | 需已选或本批成功注册的同修课程 |
| `exclusion_codes` | str[] | 不可并修/已修互斥课程代码 |

### 6.10 培养要求（Requirement）

| 字段 | 类型 | 意义 |
|---|---|---|
| `requirement_id` | str | 要求 ID |
| `programme_id` | str | 所属专业 |
| `curriculum_version` | str | 方案版本 |
| `type` | CORE/PROGRAMME_ELECTIVE/CAR/FREE_ELECTIVE | 要求性质 |
| `name` | str | 要求名称 |
| `required_credits` | num | 需满足学分 |
| `double_count_allowed` | bool | 是否允许与其他要求重复抵扣；默认 false |

### 6.11 当期开课与资格映射（Offering）

| 字段 | 类型 | 意义 |
|---|---|---|
| `offering_id` | str | 当期开课记录 ID |
| `semester_id` | str | 开课学期 |
| `subject_code` | str | 课程代码 |
| `registration_category` | str | 本场景手动选课范围，如 CAR/CORE |
| `allowed_careers` | str[] | 获准注册的身份 |
| `allowed_programme_ids` | str[] | 获准注册的专业；空数组在本设计表示未授权任何专业 |
| `curriculum_version` | str | 本条资格映射适用的培养版本 |
| `eligible_requirement_ids` | str[] | 对匹配专业/版本可用于哪些要求；非已抵扣学分 |
| `group_ids` | str[] | 本期开课班组 ID |

### 6.12 上课安排（Meeting）

| 字段 | 类型 | 意义 |
|---|---|---|
| `day` | MON/TUE/WED/THU/FRI/SAT/SUN | 星期 |
| `start` | str | HH:MM 开始时间 |
| `end` | str | HH:MM 结束时间 |
| `teaching_weeks` | int[] | 实际教学周集合；只有共同日期/周次才算冲突 |
| `venue` | str | 合成地点 |

### 6.13 教学组件（Component）

| 字段 | 类型 | 意义 |
|---|---|---|
| `component_id` | str | 组件 ID |
| `type` | LEC/TUT/LAB/SEM | Lecture/Tutorial/Lab/Seminar |
| `capacity` | int | 组件总容量；剩余名额从注册记录计算 |
| `meetings` | @Meeting[] | 该组件全部上课安排 |

### 6.14 组件选择规则（SelectionRule）

| 字段 | 类型 | 意义 |
|---|---|---|
| `type` | LEC/TUT/LAB/SEM | 组件类别 |
| `min_select` | int | 最少选择数 |
| `max_select` | int | 最多选择数 |

### 6.15 班组及组件（Group）

| 字段 | 类型 | 意义 |
|---|---|---|
| `group_id` | str | 班组 ID |
| `offering_id` | str | 所属开课记录 |
| `capacity` | int | 班组总容量，与组件容量同时约束 |
| `waitlist_enabled` | bool | 满额时是否允许候补 |
| `waitlist_capacity` | int | 班组队列容量（合成值） |
| `components` | @Component[] | 候选教学组件 |
| `selection_rules` | @SelectionRule[] | 每类组件需选择几个 |
| `allowed_combinations` | str[][] | 合法 component_id 组合白名单 |

### 6.16 专业标准计划项（StandardPlanItem）

| 字段 | 类型 | 意义 |
|---|---|---|
| `standard_item_id` | str | 标准计划项 ID |
| `programme_id` | str | 专业 |
| `curriculum_version` | str | 培养版本 |
| `requirement_id` | str | 对应培养要求 |
| `subject_code` | str | 指定课程代码 |
| `semester_id` | str | 标准建议学期 |

### 6.17 个人计划项（PlanItem）

| 字段 | 类型 | 意义 |
|---|---|---|
| `plan_item_id` | str | 稳定 ID；提前/延后时不新建重复待修项 |
| `standard_item_id` | str | 对应标准计划项 |
| `requirement_id` | str | 对应要求 |
| `subject_code` | str | 课程代码 |
| `original_semester_id` | str | 原定学期，保留历史 |
| `target_semester_id` | str | 当前有效目标学期 |
| `scheduling_status` | STANDARD/MOVED_BY_APPROVAL/NEEDS_REPLAN | 正常/获批移课/需要重排 |
| `source_adjustment_id` | str? | 生效变更 ID；无变更为 null |

### 6.18 个人修读计划（PersonalPlan）

| 字段 | 类型 | 意义 |
|---|---|---|
| `plan_id` | str | 计划 ID |
| `student_id` | str | 学生 |
| `programme_id` | str | 专业 |
| `curriculum_version` | str | 培养版本 |
| `version` | int | 个人计划乐观并发版本 |
| `items` | @PlanItem[] | 有效个人计划项 |

### 6.19 合成批准依据（Approval）

| 字段 | 类型 | 意义 |
|---|---|---|
| `approval_reference` | str | 合成批准编号 |
| `approved_by` | str | 合成系办主体；非真实个人 |
| `approved_at` | time | 批准业务时间 |
| `reason_code` | str | 提前/延后原因代码 |
| `conditions` | str[] | 批准附带条件的可读描述 |
| `waivers` | str[] | 明确豁免的规则代码；空数组表示不豁免 |
| `source` | str | 合成 fixture 或受限导入来源 |

### 6.20 个人计划变更（Adjustment）

| 字段 | 类型 | 意义 |
|---|---|---|
| `adjustment_id` | str | 变更 ID |
| `student_id` | str | 学生 |
| `plan_item_id` | str | 被修改的稳定计划项 |
| `type` | ADVANCE/DEFER | 提前或延后 |
| `from_semester_id` | str | 变更前有效学期 |
| `to_semester_id` | str | 目标学期 |
| `approval_status` | APPROVED/REJECTED/REVOKED | 批准状态；未批准申请不纳入此批准 fixture |
| `application_status` | PENDING/APPLIED/FAILED | 批准是否已应用于计划 |
| `expected_plan_version` | int | 应用前预期个人计划版本 |
| `approval` | @Approval | 合成批准依据 |

### 6.21 实际修读尝试（Attempt）

| 字段 | 类型 | 意义 |
|---|---|---|
| `attempt_id` | str | 修读尝试 ID，重修另建 |
| `student_id` | str | 学生 |
| `plan_item_id` | str? | 对应个人计划项；自由选修或既往记录可为空 |
| `semester_id` | str | 实际修读学期 |
| `subject_code` | str | 课程 |
| `registration_id` | str? | 对应注册 ID；既往成绩导入可无本服务注册记录 |
| `result` | IN_PROGRESS/PASSED/FAILED/DROPPED/EXEMPTED | 实际结果，不与批准状态混用 |

### 6.22 要求完成记录（Fulfilment）

| 字段 | 类型 | 意义 |
|---|---|---|
| `fulfilment_id` | str | 抵扣记录 ID |
| `student_id` | str | 学生 |
| `requirement_id` | str | 被满足的要求 |
| `attempt_id` | str | 对应通过/获批免修记录 |
| `credited_credits` | num | 正式计入该要求的学分 |
| `status` | CONFIRMED/REVOKED | 有效或已撤销 |

### 6.23 正式注册记录（Registration）

| 字段 | 类型 | 意义 |
|---|---|---|
| `registration_id` | str | 注册 ID |
| `student_id` | str | 学生 |
| `semester_id` | str | 注册学期 |
| `subject_code` | str | 课程 |
| `group_id` | str | 班组 |
| `component_ids` | str[] | 完整 LEC/TUT 组合 |
| `source` | DEPARTMENT_PREASSIGNED/DEPARTMENT_ADJUSTMENT/STUDENT_SUBMISSION/WAITLIST_PROMOTION | 注册来源 |
| `source_adjustment_id` | str? | 若来自获批移课，关联变更 ID |
| `plan_item_id` | str? | 对应个人应修项，可空 |
| `attempt_id` | str | 关联实际修读尝试 |
| `status` | REGISTERED/DROPPED | 注册有效/已退选 |
| `created_at` | time | 创建业务时间 |
| `dropped_at` | time? | 退选时间，未退选为 null |

### 6.24 校验原因（Blocker）

| 字段 | 类型 | 意义 |
|---|---|---|
| `code` | str | 稳定规则/错误码 |
| `message` | str | 中文可读原因 |
| `related_ids` | str[] | 相关课程、组件或记录 ID |

### 6.25 候补记录（Waitlist）

| 字段 | 类型 | 意义 |
|---|---|---|
| `entry_id` | str | 候补 ID |
| `student_id` | str | 学生 |
| `semester_id` | str | 学期 |
| `subject_code` | str | 课程 |
| `group_id` | str | 队列所属班组 |
| `component_ids` | str[] | 固定一个候选组合 |
| `status` | WAITLISTED/ENROLLED/CANCELLED/EXPIRED | 活动/补位成功/取消/到期 |
| `joined_at` | time | 入队时间；同时间按 entry_id 确定性排序 |
| `last_processed_at` | time? | 最近补位检查时间 |
| `last_blockers` | @Blocker[] | 上次未能补位原因 |
| `registration_id` | str? | 补位成功后关联注册 ID |

### 6.26 购物车项（CartItem）

| 字段 | 类型 | 意义 |
|---|---|---|
| `item_id` | str | 草稿项 ID |
| `subject_code` | str | 课程 |
| `group_id` | str | 班组 |
| `component_ids` | str[] | 选中的完整组件组合 |
| `on_full` | REJECT/WAITLIST_IF_AVAILABLE | 满额后拒绝或接受候补 |

### 6.27 购物车（Cart）

| 字段 | 类型 | 意义 |
|---|---|---|
| `cart_id` | str | 购物车 ID |
| `student_id` | str | 学生 |
| `semester_id` | str | 学期 |
| `version` | int | 草稿版本，编辑后递增 |
| `items` | @CartItem[] | 草稿项，不占位或计正式学分 |

### 6.28 单项检查结果（Check）

| 字段 | 类型 | 意义 |
|---|---|---|
| `rule` | str | 检查规则代码 |
| `passed` | bool | 是否通过 |
| `message` | str | 说明 |

### 6.29 预览课程结果（PreviewItem）

| 字段 | 类型 | 意义 |
|---|---|---|
| `item_id` | str | 购物车项 ID |
| `expected_outcome` | REGISTERED/WAITLISTED/BLOCKED | 预计结果 |
| `checks` | @Check[] | 执行的校验 |
| `blockers` | @Blocker[] | 阻断原因 |
| `warnings` | str[] | 候补等需用户注意的信息 |

### 6.30 学分投影（Projection）

| 字段 | 类型 | 意义 |
|---|---|---|
| `registered_before` | num | 正式注册当前总学分 |
| `registered_after` | num | 本次提交成功后的预计正式总学分 |
| `waitlist_before` | num | 当前活动候补总学分 |
| `waitlist_after` | num | 本次后的预计活动候补学分 |

### 6.31 预览记录（含退选等）（Preview）

| 字段 | 类型 | 意义 |
|---|---|---|
| `preview_id` | str | 预览凭据 ID |
| `student_id` | str | 学生 |
| `semester_id` | str | 学期 |
| `action` | CART_SUBMIT/DROP/CANCEL_WAITLIST/CHANGE_COMPONENT | 动作类型 |
| `target_id` | str | 购物车/注册/候补目标 ID |
| `cart_version` | int? | 购物车版本；非购物车动作可空 |
| `plan_version` | int? | 个人计划版本；无个人计划的角色可空 |
| `state_fingerprint` | str | 影响结果的资格/名额/组合快照指纹 |
| `expires_at` | time | 凭据到期时间 |
| `can_submit` | bool | 预览是否无阻断项 |
| `items` | @PreviewItem[] | 购物车逐项结果；其他动作可为空 |
| `credit_projection` | @Projection | 动作前后学分投影 |
| `requested_group_id` | str? | 换班预览绑定的新班组；其他动作 null |
| `requested_component_ids` | str[] | 换班预览绑定的新组件组合；其他动作为空数组 |

### 6.32 提交逐项结果（SubmissionResult）

| 字段 | 类型 | 意义 |
|---|---|---|
| `item_id` | str | 对应草稿项 |
| `outcome` | REGISTERED/WAITLISTED | 已注册或已候补 |
| `registration_id` | str? | 注册成功记录 |
| `waitlist_entry_id` | str? | 候补成功记录 |

### 6.33 选课提交结果（Submission）

| 字段 | 类型 | 意义 |
|---|---|---|
| `submission_id` | str | 提交 ID |
| `student_id` | str | 学生 |
| `semester_id` | str | 学期 |
| `preview_id` | str | 已确认预览 |
| `reference_number` | str | 用户可记录的合成参考号 |
| `status` | COMMITTED | 事务成功提交；阻断错误不留半完成注册 |
| `results` | @SubmissionResult[] | 各项最终结果 |
| `created_at` | time | 提交时间 |

### 6.34 模拟邮件/通知（Notification）

| 字段 | 类型 | 意义 |
|---|---|---|
| `notification_id` | str | 通知 ID |
| `student_id` | str | 收件学生 |
| `type` | WAITLIST_ENROLLED | 当前模拟补位成功通知 |
| `channel` | MOCK_EMAIL | 仅模拟邮件 |
| `recipient` | str | example.invalid 地址 |
| `subject` | str | 标题 |
| `body` | str | 正文 |
| `related_registration_id` | str | 关联已成功注册记录 |
| `delivery_status` | PENDING/DELIVERED/FAILED | 投递状态，失败不撤销注册 |
| `attempt_count` | int | 投递次数 |
| `read_at` | time? | 读取时间 |
| `created_at` | time | 生成时间 |

### 6.35 审计/变更事件（Event）

| 字段 | 类型 | 意义 |
|---|---|---|
| `event_id` | str | 事件 ID |
| `student_id` | str | 相关学生 |
| `type` | str | 计划应用、注册、退选、补位等事件代码 |
| `related_id` | str | 相关业务记录 ID |
| `before` | json | 变更前快照；其内容遵循相关实体结构 |
| `after` | json | 变更后快照 |
| `effective_at` | time | 事件生效时间 |

### 6.36 幂等结果（内部）（Idempotency）

| 字段 | 类型 | 意义 |
|---|---|---|
| `key` | str | 客户端幂等键 |
| `student_id` | str | 主体 |
| `action` | str | 命令类型 |
| `target_id` | str | 目标资源 |
| `request_hash` | str | 请求参数摘要 |
| `http_status` | int | 首次响应状态码 |
| `response_body` | json | 缓存的完整响应，遵循响应信封 |
| `expires_at` | time | 键记录失效时间 |

### 6.37 开发会话（内部，可选）（Session）

| 字段 | 类型 | 意义 |
|---|---|---|
| `session_id` | str | 合成会话 ID |
| `student_id` | str | 绑定的模拟学生 |
| `token_hash` | str | 只保存令牌摘要，不在数据中放可用真实凭据 |
| `expires_at` | time | 会话到期时间 |
| `revoked_at` | time? | 撤销时间 |

### 6.38 补位任务执行记录（内部）（TopUpRun）

| 字段 | 类型 | 意义 |
|---|---|---|
| `run_id` | str | 执行 ID |
| `semester_id` | str | 当前学期 |
| `started_at` | time | 执行时间 |
| `status` | COMPLETED/FAILED | 运行结果 |
| `processed_entry_ids` | str[] | 本轮检查的请求 |
| `enrolled_entry_ids` | str[] | 本轮补位成功请求 |
| `created_notification_ids` | str[] | 产生的通知 ID |

## 7. 来源与版本关系

本文整理既有设计与本次合成数据，不新增官方规则断言。学校规则来源及未确认行为见 v0.2（历史设计稿，未随仓库发布） 与 v0.3（历史设计稿，未随仓库发布）。所有合成日期、课程容量、专业、个人安排和研究生首轮限额均不得作为学校真实数据使用。

v0.4新增的是完整字段合同、统一样例ID及完整调用链；不是宣称上述接口已经全部上线。可选扩展与内部控制是设计目录，实施时可按题目范围分阶段启用。
