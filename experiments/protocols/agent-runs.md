# S-* 代理运行协议（Phase 0b 执行时遵守）

1. 输入：experiments/configs/inputs-manifest.json 冻结的第 7/15 章文本与契约
   （执行前 `inputs.verify_manifest` 须复验通过，哈希不符即停，不得带病执行）。
2. 执行：由代理（Claude Code，模型与 configs/models.json 的 b01_main 同族同款）按
   .agents/skills 冻结版本完成 S-Full（完整 S0–S7 语义工作）或对应消融：
   - S−S3：跳过 S3 身份对齐阶段，实体以名称精确匹配（casefold）去重；
   - S−Evidence（目录名约定为 **S-NoEvidence**，避免与 "S-" 前缀规则混淆）：
     S2 阶段不要求证据跨度绑定（evidence.csv 允许缺省），其余照常；
   - S−ContextRules：使用 9 类词表但去掉 taxonomy-registry.md 的语境边界规则
     （REV-016/036 等），按字面类型分类。
3. 产出：写 experiments/runs/<S-系统名>/<run_id>/（S-Full / S-S3 / S-NoEvidence /
   S-ContextRules），布局与 B0–B3 一致（entities/relations/cost.jsonl 必备；
   qualifiers 非空时写文件、空不写（write_run_dir 布局约定，validate 放行）；
   evidence.csv 除 S-NoEvidence 外应提供——缺失 validate 仅记 warning，
   不阻断打包）。实体 id 用 KU 路径形式（units/<type>/<slug>）；direction 按谓词
   受控语义（同 goldadapt 派生口径，对称谓词按原文语义判断并记录）。
4. 成本：每阶段一行 cost.jsonl（tokens 按代理上下文用量如实估算，usd 按
   models.json 价格；估算值在 note 字段标 "estimated"——如实呈现，不精确不虚报）。
   system 字段必须等于 run 目录的父目录名（与 rule_layer 的 cost 守卫同口径）。
5. 冻结：runpack.validate 通过后该 run 目录不再修改；重跑用新 run_id。
6. 归档：执行记录（代理会话要点、规则快照 commit hash）写
   experiments/runs/<sys>/<run_id>/_meta.json。
7. 阶段→产物投影（Phase 0b 硬门槛）：
   - 范围：仅处理 inputs-manifest 冻结的第 7/15 章（S2 语义工作限于该两章段落；
     全书表不读入）。
   - 实体：该两章产出的 KU（units/<type>/<slug>）；entities.csv 的 name 用 KU
     中文名，type 用九类单数。
   - 关系：仅 status=formal 的 S6 裁决结果入 relations.csv；origin 按
     relations.csv 的 origin 值（book/external）；direction 派生口径同 goldadapt
     （对称谓词由代理按原文语义定向并记录判断依据）。
   - 限定：qualifiers.csv 取 S6 formal 关系的 time/role/scope 限定列（有值才
     出行）——S2 断言级限定不进（那是断言层产物）。
   - 证据：evidence.csv 每条 formal 关系对应 source_file/source_span
     （S-NoEvidence 除外）。
   - run_id 格式：r<N>-<yyyymmdd>（如 r1-20261101）；重复轮次递增 N。
   - 对称谓词定向依据与消融差异说明写 _meta.json（键：direction_decisions /
     ablation_delta）。
