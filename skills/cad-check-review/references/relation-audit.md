# 关系库和跨幅计量

在总入口使用 `cad.py relations`。inspect 和 quantities 读取已有版本；migrate 不覆盖已有库；impact 沿对象关系读取影响，不直接改图。

```text
relations inspect --db 原库 --project 工程号 --drawing-sha256 完整指纹
relations migrate --source 原库 --out 新副本
relations quantities --db 新副本 --project 工程号 --drawing-sha256 完整指纹
relations impact --input 当前对象变动.json
```

同版多条记录要加 --revision-id。计量需独立批准的范围和 SHA，输入 --approval 与 --approval-sha256，摘要与 inspect 的 quantity_basis_sha256 对应。按工程、版本、物理身份、计量名称及单位核一次；冲突、两级资格缺失或批准范围不完整时不报总量。跨版同号不自动认同一实物。impact 的 --identity 与 --identity-sha256 用于有证据的直接对应，分裂和合并单独核。迁移保持原表和历史路径，inspect 的 --source-map 按 JSON 中明确列出的旧绝对根目录到新根目录验文件字节，不改原库。返回 3 表示有未解决的证据，2 表示输入无效。
