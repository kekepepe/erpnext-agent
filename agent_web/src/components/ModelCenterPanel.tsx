import React, { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type { ModelPreset, ModelProvider } from "../types/api";

interface ModelCenterPanelProps {
  onChanged: () => Promise<void>;
}

export const ModelCenterPanel: React.FC<ModelCenterPanelProps> = ({ onChanged }) => {
  const { actor } = useSession();
  const [presets, setPresets] = useState<ModelPreset[]>([]);
  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [selectedPresetType, setSelectedPresetType] = useState("minimax_coding");
  const [name, setName] = useState("MiniMax Coding Plan");
  const [protocol, setProtocol] = useState<"openai" | "anthropic">("anthropic");
  const [baseUrl, setBaseUrl] = useState("https://api.minimaxi.com/anthropic");
  const [modelId, setModelId] = useState("MiniMax-M2.5");
  const [apiKey, setApiKey] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [statusMsg, setStatusMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAll = async () => {
    const [pList, saved] = await Promise.all([apiClient.getPresets(), apiClient.listProviders()]);
    setPresets(pList);
    setProviders(saved);
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const applyPreset = (presetType: string) => {
    setSelectedPresetType(presetType);
    const preset = presets.find((p) => p.providerType === presetType);
    if (!preset) return;
    setName(preset.label);
    setProtocol(preset.protocol);
    setBaseUrl(preset.defaultBaseUrl);
    setModelId(preset.defaultModelId);
    setStatusMsg(null);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setStatusMsg(null);
    try {
      await apiClient.upsertProvider(
        {
          name,
          providerType: selectedPresetType,
          protocol,
          baseUrl,
          modelId,
          apiKey,
          isActive,
        },
        actor,
      );
      setApiKey("");
      await loadAll();
      await onChanged();
      setStatusMsg({ type: "ok", text: "模型配置已加密保存（API Key 仅服务端密文落库，前端绝不回显明文）。" });
    } catch (err) {
      setStatusMsg({ type: "err", text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleTest = async (providerId?: string) => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.testConnection(
        providerId ? { providerId } : { protocol, baseUrl, modelId, apiKey },
      );
      setStatusMsg({
        type: "ok",
        text: `连通性测试通过！模型回复：“${res.replyPreview}”（耗时 ${res.latencyMs}ms）`,
      });
    } catch (err) {
      setStatusMsg({ type: "err", text: err instanceof Error ? err.message : "连通性测试失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleActivate = async (id: string) => {
    await apiClient.activateProvider(id);
    await loadAll();
    await onChanged();
  };

  const handleDelete = async (id: string) => {
    await apiClient.deleteProvider(id);
    await loadAll();
    await onChanged();
  };

  const currentPreset = presets.find((p) => p.providerType === selectedPresetType);

  return (
    <div style={{ display: "grid", gap: 18, maxWidth: 980 }}>
      <section className="panel">
        <div className="panel-header">
          <h2>添加自带模型（BYOK — DeepSeek API / MiniMax Coding Plan）</h2>
          <span className="badge ok">Fernet 加密存储 · 脱敏展示</span>
        </div>
        <div className="panel-body">
          <div className="quick-chips" style={{ marginBottom: 14 }}>
            {presets.map((p) => (
              <button
                key={p.providerType}
                type="button"
                className={`btn ${selectedPresetType === p.providerType ? "primary" : ""}`}
                onClick={() => applyPreset(p.providerType)}
              >
                {p.label}
              </button>
            ))}
          </div>

          {currentPreset?.notes && (
            <p style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 0, marginBottom: 14 }}>
              说明：{currentPreset.notes}
            </p>
          )}

          <form onSubmit={handleSave} style={{ display: "grid", gap: 12 }}>
            <div className="form-grid">
              <div className="field">
                <label>配置名称</label>
                <input value={name} onChange={(e) => setName(e.target.value)} required />
              </div>
              <div className="field">
                <label>接口协议</label>
                <select value={protocol} onChange={(e) => setProtocol(e.target.value as "openai" | "anthropic")}>
                  <option value="anthropic">Anthropic Messages API（MiniMax Coding Plan）</option>
                  <option value="openai">OpenAI Chat Completions API（DeepSeek API）</option>
                </select>
              </div>
              <div className="field">
                <label>Base URL</label>
                <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} required />
              </div>
              <div className="field">
                <label>模型 ID（可手填新版本）</label>
                <input
                  value={modelId}
                  onChange={(e) => setModelId(e.target.value)}
                  placeholder="例如 MiniMax-M2.5 / deepseek-chat"
                  required
                />
              </div>
            </div>

            <div className="field">
              <label>API Key / Coding Plan Key</label>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="输入您的 API Key（仅加密存于本机 data 目录，不会进入 Git）"
                required
              />
            </div>

            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
              <input type="checkbox" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />
              保存后立即设为当前默认模型
            </label>

            {statusMsg && <div className={`alert-box ${statusMsg.type}`}>{statusMsg.text}</div>}

            <div style={{ display: "flex", gap: 10 }}>
              <button className="btn primary" type="submit" disabled={busy}>
                保存模型配置
              </button>
              <button
                className="btn"
                type="button"
                disabled={busy || !apiKey.trim()}
                onClick={() => void handleTest()}
              >
                测试连通性
              </button>
            </div>
          </form>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>已保存的模型列表</h2>
          <span className="badge">{providers.length} 项</span>
        </div>
        <div className="panel-body">
          {providers.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              尚未添加模型。不添加模型时，Batch 1 仍可通过本地规则回退完成报价单演练；添加 DeepSeek 或 MiniMax Coding Plan 后将优先走真实模型解析。
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>协议 / 模型</th>
                  <th>Base URL</th>
                  <th>密钥（已脱敏）</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {providers.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <strong>{item.name}</strong>{" "}
                      {item.isActive && <span className="badge ok">当前启用</span>}
                    </td>
                    <td>
                      {item.protocol} / <code>{item.modelId}</code>
                    </td>
                    <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>{item.baseUrl}</td>
                    <td>
                      <code>{item.keyMasked}</code>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6 }}>
                        {!item.isActive && (
                          <button className="btn" onClick={() => void handleActivate(item.id)}>
                            启用
                          </button>
                        )}
                        <button className="btn" onClick={() => void handleTest(item.id)}>
                          测通
                        </button>
                        <button className="btn danger" onClick={() => void handleDelete(item.id)}>
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
};
