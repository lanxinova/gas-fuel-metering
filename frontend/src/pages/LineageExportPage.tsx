import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Statistic,
  Tag,
  Typography,
  message,
} from "antd";
import { CopyOutlined, ExportOutlined, ReloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { http } from "../api/client";
import dayjs from "dayjs";
import { useEffect, useState } from "react";
import {
  exportFuelLineage,
  listGCReadings,
  listMeteringReadings,
  type GasLineageExportEnvelope,
  type GCReading,
  type MeteringReading,
} from "../api/resources";

const { Text } = Typography;

export default function LineageExportPage() {
  const [meteringList, setMeteringList] = useState<MeteringReading[]>([]);
  const [gcList, setGcList] = useState<GCReading[]>([]);
  const [meteringId, setMeteringId] = useState<number | undefined>(undefined);
  const [gcId, setGcId] = useState<number | undefined>(undefined);
  const [operatorTimezone, setOperatorTimezone] = useState("Asia/Shanghai");
  const [timeEvidence, setTimeEvidence] = useState("运行值班按中控室北京时间核对标况流量与色谱组分读数");
  const [maxGapMin, setMaxGapMin] = useState(30);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [envelope, setEnvelope] = useState<GasLineageExportEnvelope | null>(null);

  const [rawExport, setRawExport] = useState("");
  const [turbineOutput, setTurbineOutput] = useState<Array<{ gas_turbine_code: string; measured_power_mw: number | null; latest_calc_time: string | null }>>([]);
  const [readError, setReadError] = useState("");
  const readOutput = async () => {
    setTurbineOutput([]);
    setReadError("");
    try {
      const response = await http.get("/integration/turbine-output");
      setTurbineOutput(response.data.turbines);
      if (!response.data.turbines.length) setReadError("燃机系统尚无机组记录");
    } catch {
      setReadError("出力回读失败，请检查燃机连接与服务间鉴权。");
    }
  };

  const loadCandidates = async () => {
    setLoading(true);
    try {
      const [mRes, gRes] = await Promise.all([
        listMeteringReadings({ validity: "VALID", size: 50 }),
        listGCReadings({ validity: "VALID", size: 50 }),
      ]);
      setMeteringList(mRes.items);
      setGcList(gRes.items);
      if (mRes.items.length > 0 && meteringId === undefined) setMeteringId(mRes.items[0].id);
      if (gRes.items.length > 0 && gcId === undefined) setGcId(gRes.items[0].id);
    } catch {
      message.error("加载 VALID 计量/色谱读数失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCandidates();
  }, []);

  const handleExport = async () => {
    if (!meteringId || !gcId) {
      message.warning("请先选择有效的计量读数与色谱读数");
      return;
    }
    setExporting(true);
    setErrorMsg(null);
    try {
      const data = await exportFuelLineage({
        metering_reading_id: meteringId,
        gc_reading_id: gcId,
        operator_timezone: operatorTimezone.trim() || "Asia/Shanghai",
        time_evidence: timeEvidence.trim(),
        max_time_gap_minutes: maxGapMin,
      });
      setEnvelope(JSON.parse(data));
      setRawExport(data);
      message.success("已生成带 SHA-256 摘要的 gas-metering-lineage/v1 血缘载荷");
    } catch (err: any) {
      const detail = err?.response?.data?.detail || "血缘导出被拦截";
      setErrorMsg(String(detail));
      setEnvelope(null);
    } finally {
      setExporting(false);
    }
  };

  const handleCopyJson = async () => {
    if (!envelope) return;
    try {
      await navigator.clipboard.writeText(rawExport);
      message.success("已复制规范 JSON 血缘载荷，可直接粘贴到燃机性能系统“血缘试算”页");
    } catch {
      message.warning("浏览器不支持剪贴板写入，请直接从下方文本框手动复制");
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Alert
        type="info"
        showIcon
        message="燃气计量与色谱热值跨系统血缘导出（gas-metering-lineage/v1）"
        description="仅允许 VALID 状态且时间差在容差内的同站计量与色谱读数打包导出；载荷显式包含 MJ/Nm³ 与 kJ/Nm³ 双单位、20℃/101.325 kPa 参比标况、检定状态快照与 SHA-256 内容摘要，不作为贸易交接或在线 DCS 闭环控制信号。"
      />

      <Card
        title={(
          <Space>
            <SafetyCertificateOutlined />
            <span>选择 VALID 计量读数与色谱读数</span>
          </Space>
        )}
        extra={(
          <Space>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={loadCandidates}>刷新候选读数</Button>
            <Button type="primary" icon={<ExportOutlined />} loading={exporting} onClick={handleExport}>生成血缘载荷</Button>
          </Space>
        )}
      >
        <Row gutter={[12, 12]}>
          <Col xs={24} md={12}>
            <Text type="secondary">VALID 计量读数（温压补偿标况流量）</Text>
            <Select
              style={{ width: "100%", marginTop: 4 }}
              placeholder="选择计量读数"
              value={meteringId}
              onChange={setMeteringId}
              options={meteringList.map((m) => ({
                value: m.id,
                label: `#${m.id} | 站#${m.station_id} | ${dayjs(m.ts).format("MM-DD HH:mm")} | ${Number(m.normal_volume_rate_nm3h).toFixed(1)} Nm³/h`,
              }))}
            />
          </Col>
          <Col xs={24} md={12}>
            <Text type="secondary">VALID 气相色谱读数（GB/T 11062 热值/沃泊）</Text>
            <Select
              style={{ width: "100%", marginTop: 4 }}
              placeholder="选择色谱读数"
              value={gcId}
              onChange={setGcId}
              options={gcList.map((g) => ({
                value: g.id,
                label: `#${g.id} | GC#${g.gc_id} | ${dayjs(g.ts).format("MM-DD HH:mm")} | LHV ${Number(g.lhv_mj_nm3).toFixed(3)} MJ/Nm³`,
              }))}
            />
          </Col>
          <Col xs={12} md={6}>
            <Text type="secondary">操作者时区声明</Text>
            <Input style={{ marginTop: 4 }} value={operatorTimezone} onChange={(e) => setOperatorTimezone(e.target.value)} />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">最大时间差 (分钟)</Text>
            <InputNumber style={{ width: "100%", marginTop: 4 }} min={1} max={240} value={maxGapMin} onChange={(v) => setMaxGapMin(v ?? 30)} />
          </Col>
          <Col xs={24} md={14}>
            <Text type="secondary">时间依据说明（必填）</Text>
            <Input style={{ marginTop: 4 }} value={timeEvidence} onChange={(e) => setTimeEvidence(e.target.value)} />
          </Col>
        </Row>

        {errorMsg && (
          <Alert
            type="error"
            showIcon
            style={{ marginTop: 12 }}
            message="血缘导出校验拦截"
            description={errorMsg}
          />
        )}
      </Card>

      <Card title="燃机出力回读" extra={<Button onClick={readOutput}>读取最新出力</Button>}>
        {readError && <Alert type="warning" message={readError} />}
        {turbineOutput.map((row) => <p key={row.gas_turbine_code}>
          {row.gas_turbine_code} · {row.measured_power_mw === null ? "暂无性能计算记录" : row.measured_power_mw + " MW"} {row.latest_calc_time}
        </p>)}
      </Card>
      {envelope && (
        <Card
          title={(
            <Space>
              <span>已生成规范血缘载荷</span>
              <Tag color="green">{envelope.schema_version}</Tag>
              <Tag color="blue">SHA-256: {envelope.content_sha256.slice(0, 12)}...</Tag>
            </Space>
          )}
          extra={(
            <Button type="primary" icon={<CopyOutlined />} onClick={handleCopyJson}>
              复制规范 JSON（供燃机性能系统验签）
            </Button>
          )}
        >
          <Space direction="vertical" size={14} style={{ width: "100%" }}>
            <Row gutter={[12, 12]}>
              <Col xs={12} md={6}><Statistic title="标况体积流量" value={envelope.metering.normal_volume_rate_nm3h} suffix="Nm³/h" precision={2} /></Col>
              <Col xs={12} md={6}><Statistic title="低位热值 (kJ/Nm³)" value={envelope.gas_quality.lhv_kj_nm3} suffix="kJ/Nm³" precision={1} /></Col>
              <Col xs={12} md={6}><Statistic title="沃泊指数 (kJ/Nm³)" value={envelope.gas_quality.wobbe_kj_nm3} suffix="kJ/Nm³" precision={1} /></Col>
              <Col xs={12} md={6}><Statistic title="燃料热输入功率" value={envelope.thermal_input_mw} suffix="MWth" precision={3} /></Col>
            </Row>

            <Descriptions size="small" bordered column={{ xs: 1, md: 3 }}>
              <Descriptions.Item label="计量站 / 气源">{envelope.station_code} / {envelope.gas_source_code || "-"}</Descriptions.Item>
              <Descriptions.Item label="参比标况">{envelope.reference_condition.reference_temp_c}℃ / {envelope.reference_condition.reference_pressure_kpa} kPa ({envelope.reference_condition.humidity_basis})</Descriptions.Item>
              <Descriptions.Item label="读数时间差">{envelope.time_gap_seconds} s</Descriptions.Item>
              <Descriptions.Item label="计量站检定快照">
                <Tag color={envelope.calibration_snapshots.metering_station.status === "VALID" ? "green" : "orange"}>
                  {envelope.calibration_snapshots.metering_station.status}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="色谱仪检定快照">
                <Tag color={envelope.calibration_snapshots.gc_analyzer.status === "VALID" ? "green" : "orange"}>
                  {envelope.calibration_snapshots.gc_analyzer.status}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="双单位 LHV">{envelope.gas_quality.lhv_mj_nm3} MJ/Nm³ = {envelope.gas_quality.lhv_kj_nm3} kJ/Nm³</Descriptions.Item>
            </Descriptions>

            <Input.TextArea
              readOnly
              rows={10}
              style={{ fontFamily: "monospace", fontSize: 12 }}
              value={rawExport}
            />
          </Space>
        </Card>
      )}
    </Space>
  );
}
