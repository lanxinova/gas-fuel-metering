# 燃气计量与对账 · AI 交接

仓库 `lanxinova/gas-fuel-metering`，默认分支 `main`，本指南核对的源码提交 `a9ce222ef91a86c2cc34c76e659a08cd7d2b612c`。

## 接手顺序

读取 [AGENTS.md](AGENTS.md)、[README.md](README.md) 和主仓 [AI 导入指南](https://github.com/lanxinova/smart-power-plant/blob/main/AI-IMPORT.md)。开发前对照中央任务台账、目标分支和 Git 状态。复现时按需检出本页固定提交。

## 业务链路

气源与计量站 → 燃气读数及气相色谱记录 → 计量质量判断 → 日对账与差异说明。

## 源码入口

- [backend/routers/readings.py](backend/routers/readings.py)
- [backend/routers/gc_analyzers.py](backend/routers/gc_analyzers.py)
- [backend/routers/reconciliation.py](backend/routers/reconciliation.py)
- [backend/services/metering_quality.py](backend/services/metering_quality.py)
- [backend/services/fuel_lineage_export.py](backend/services/fuel_lineage_export.py)
- [backend/routers/integration.py](backend/routers/integration.py)
- [backend/services/integration_client.py](backend/services/integration_client.py)
- [frontend/src/pages/LineageExportPage.tsx](frontend/src/pages/LineageExportPage.tsx)

## 改动时优先核查

- 区分读数、工况量、标况量和热值口径。修改对账时用时间窗、计量质量及缺测回归验证。
- 查本仓 CI 的后端测试从仓库根目录运行。涉及燃机引用时核对双方数据时间和字段。

## 局部回归

按仓内 README 和 [CI 配置](.github/workflows/quality.yml) 安装依赖。建议先在新终端复跑任务相关用例，再按 CI 扩大验证范围。

```bash
python -m pytest -q backend/tests/test_pressure_temp_compensation.py backend/tests/test_heating_value.py backend/tests/test_reconciliation_quality.py
```

界面改动在 `frontend/` 运行 `npm ci && npm run build`。交接时保存实际 SHA、复跑结果与未覆盖边界。演示和验证使用虚构数据。
