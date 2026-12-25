import React, { useCallback, useEffect, useMemo, useState } from "react";
import { apiClient, getApiBase } from "../../api/client";
import { useSession } from "../../state/session";
import type {
  AgentConnectorAuditLog,
  AgentConnectorConfirmationItem,
  AgentConnectorTokenIssueResult,
  AgentConnectorTokensData,
  AgentL4NativeAction,
  AgentMyPermissionsData,
  AgentPolicyMatrixData,
  AgentRolePolicy,
  AgentRoleToolOverride,
  AgentToolCatalogItem,
  AuthWhoAmI,
} from "../../types/api";
import {
  formatActorDisplay,
  formatAgentToolName,
  formatAuthMode,
  formatBatchLabel,
  formatConfirmationStatus,
  formatConnectorActionLabel,
  formatConnectorAuditStatus,
  formatConnectorClientHint,
  formatConnectorErpMode,
  formatConnectorProtocol,
  formatConnectorTokenStatus,
  formatDraftDocType,
  formatFieldLabel,
  formatLocalDateTime,
  formatOperatorName,
  formatRiskLevel,
  formatRoleName,
} from "../../utils/zhLabels";

interface AgentPermissionsPanelProps {
  authInfo?: AuthWhoAmI | null;
  onPolicyUpdated?: () => Promise<void> | void;
}

const CANONICAL_ROLE_ORDER = [
  "enterprise_director",
  "enterprise_finance_purchase",
  "enterprise_warehouse",
  "enterprise_clerk",
  "sales_clerk",
  "sales_manager",
  "purchase_clerk",
  "purchase_manager",
  "warehouse_clerk",
  "director",
  "system_manager",
];

const CANONICAL_ROLE_ALIASES: Record<string, string> = {
  企业主管: "enterprise_director",
  财务与采购负责人: "enterprise_finance_purchase",
  仓库负责人: "enterprise_warehouse",
  业务员: "enterprise_clerk",
};

const ACTIVE_ENTERPRISE_ROLE_CODES = new Set([
  "enterprise_director",
  "enterprise_finance_purchase",
  "enterprise_warehouse",
  "enterprise_clerk",
  "system_manager",
]);

function isActiveEnterpriseRole(rolePolicy: AgentRolePolicy): boolean {
  const code = CANONICAL_ROLE_ALIASES[rolePolicy.canonicalRole] || rolePolicy.roleCode || rolePolicy.canonicalRole;
  return ACTIVE_ENTERPRISE_ROLE_CODES.has(code) || rolePolicy.canonicalRole === "System Manager";
}

const ENTERPRISE_ROLE_SUBTITLES: Record<string, string> = {
  enterprise_director: "销售审批 · 全系统权限 · 库存直改",
  企业主管: "销售审批 · 全系统权限 · 库存直改",
  enterprise_finance_purchase: "采购与财务审批 · 全系统权限 · 库存只读",
  财务与采购负责人: "采购与财务审批 · 全系统权限 · 库存只读",
  enterprise_warehouse: "仓储入出库与锁仓管理",
  仓库负责人: "仓储入出库与锁仓管理",
  enterprise_clerk: "采销日常业务处理 · 库存只读",
  业务员: "采销日常业务处理 · 库存只读",
};

const PRESET_SENSITIVE_FIELDS = [
  "costPrice",
  "minimumSale",
  "supplierBasePrice",
  "purchasePrice",
  "estimatedMarginPct",
  "contactPhone",
  "contactEmail",
  "contactAddress",
];

const DEFAULT_L4_ACTIONS: AgentL4NativeAction[] = [
  { action: "approval", zhName: "业务审批", note: "报价、采销订单与入库审批须在原业务审批流由有权人员办理。" },
  { action: "formal_submit", zhName: "正式提交", note: "草稿转为正式单据须在原 ERP 表单确认提交。" },
  { action: "stock_posting", zhName: "收发货过账", note: "出库扣减与入库过账涉及实物账务，严禁由模型自动执行。" },
  { action: "payment", zhName: "收付款与财务过账", note: "资金往来与总账记账仅在原生财务入口办理。" },
  { action: "delete", zhName: "删除历史单据", note: "禁止通过对话或工具删除任何单据或台账。" },
  { action: "external_send", zhName: "对外发送资料", note: "禁止自动外发邮件、消息或向外部系统推送企业单据。" },
  { action: "permission_change", zhName: "权限与角色变更", note: "岗位权限配置仅可由管理员在本设置页人工保存，不可由模型调用修改。" },
];

function riskClass(level?: string): string {
  const norm = (level || "").trim().toLowerCase();
  if (norm === "l0" || norm === "l1" || norm === "l2" || norm === "l3" || norm === "l4") {
    return norm;
  }
  return "l0";
}

function isRoleAllowedByErp(tool: AgentToolCatalogItem, rolePolicy: AgentRolePolicy): boolean {
  if (!Array.isArray(tool.erpAllowedRoles)) return false;
  if (tool.erpAllowedRoles.includes("*")) return true;
  return (
    tool.erpAllowedRoles.includes(rolePolicy.canonicalRole) ||
    tool.erpAllowedRoles.includes(rolePolicy.roleCode)
  );
}

function parseWarehouseInput(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(/[,，\n]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  );
}

function formatScopeText(list: string[] | null | undefined, allText: string, emptyText: string): string {
  if (list === null || list === undefined) return allText;
  if (list.length === 0) return emptyText;
  return list.join("、");
}

function getRoleSortIndex(rolePolicy: AgentRolePolicy): number {
  const byCode = CANONICAL_ROLE_ORDER.indexOf(rolePolicy.roleCode);
  if (byCode !== -1) return byCode;
  const byCanonical = CANONICAL_ROLE_ORDER.indexOf(rolePolicy.canonicalRole);
  if (byCanonical !== -1) return byCanonical;
  const alias = CANONICAL_ROLE_ALIASES[rolePolicy.canonicalRole] || CANONICAL_ROLE_ALIASES[rolePolicy.roleCode];
  if (alias) {
    const byAlias = CANONICAL_ROLE_ORDER.indexOf(alias);
    if (byAlias !== -1) return byAlias;
  }
  return 99;
}

function getRoleSubtitle(rolePolicy: AgentRolePolicy): string {
  return (
    ENTERPRISE_ROLE_SUBTITLES[rolePolicy.roleCode] ||
    ENTERPRISE_ROLE_SUBTITLES[rolePolicy.canonicalRole] ||
    ""
  );
}

function getRoleKey(rolePolicy: AgentRolePolicy): string {
  return rolePolicy.roleCode || rolePolicy.canonicalRole;
}

function formatPolicySummary(summary?: string): string {
  if (!summary) return "更新岗位权限策略";
  return summary
    .replace(/\bcanExport\b/g, "允许导出文件")
    .replace(/\ballowSanitizedLlm\b/g, "允许传递脱敏内容给模型")
    .replace(/\ballowedWarehouses\b/g, "限制访问仓库")
    .replace(/\bblockedFields\b/g, "隐藏/脱敏字段")
    .replace(/\btoolOverrides\b/g, "工具启停与确认策略");
}

function formatDiffValue(value: unknown, fieldKey?: string, toolNameMap?: Record<string, string>): string {
  if (value === null || value === undefined || value === "") return "无 / 默认";
  if (typeof value === "boolean") return value ? "允许 / 开启" : "禁止 / 关闭";
  if (Array.isArray(value)) {
    if (value.length === 0) return "空（默认）";
    return value.map((item) => (typeof item === "string" ? formatFieldLabel(item) : String(item))).join("、");
  }
  if (typeof value === "object") {
    const obj = value as Record<string, unknown>;
    if (fieldKey === "toolOverrides") {
      const entries = Object.entries(obj);
      if (entries.length === 0) return "默认全部遵循 ERP 授权";
      return entries
        .map(([tid, cfg]) => {
          const tName = toolNameMap?.[tid] || tid;
          if (cfg && typeof cfg === "object") {
            const c = cfg as Record<string, unknown>;
            const flags: string[] = [];
            if ("enabled" in c) flags.push(c.enabled ? "启用" : "禁用");
            if (c.requireConfirm) flags.push("提高确认");
            if (c.dataScopeNote) flags.push(`范围：${String(c.dataScopeNote)}`);
            return `${tName}（${flags.join("/")}）`;
          }
          return `${tName}（${cfg ? "启用" : "禁用"}）`;
        })
        .join("；");
    }
    const parts: string[] = [];
    if ("enabled" in obj) parts.push(obj.enabled ? "启用" : "禁用");
    if ("requireConfirm" in obj) parts.push(obj.requireConfirm ? "提高确认" : "常规确认");
    if ("dataScopeNote" in obj && obj.dataScopeNote) parts.push(`范围：${String(obj.dataScopeNote)}`);
    if (parts.length > 0) return parts.join(" · ");
    return JSON.stringify(obj);
  }
  return String(value);
}

const CONNECTOR_CLIENT_OPTIONS = [
  { value: "antigravity", label: "Antigravity" },
  { value: "codex", label: "Codex" },
  { value: "minimax_code", label: "MiniMax Code" },
  { value: "workbuddy", label: "WorkBuddy" },
  { value: "other", label: "其他外部智能体" },
] as const;

const CONNECTOR_EXPIRY_OPTIONS = [
  { value: 7, label: "7 天" },
  { value: 30, label: "30 天（推荐）" },
  { value: 90, label: "90 天" },
  { value: 180, label: "180 天" },
  { value: 365, label: "365 天" },
] as const;

async function copyTextToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below when clipboard API is blocked on non-HTTPS iframe
  }
  if (typeof document === "undefined") return false;
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    document.body.removeChild(textarea);
  }
}

function formatConnectorDiffEntry(entry: unknown): { label: string; before?: string; after?: string; text?: string } {
  if (typeof entry === "string") {
    return { label: "变更项", text: entry };
  }
  if (entry && typeof entry === "object") {
    const obj = entry as Record<string, unknown>;
    const rawField = typeof obj.field === "string" ? obj.field : "";
    const label =
      (typeof obj.label === "string" && obj.label.trim()) ||
      (rawField ? formatFieldLabel(rawField) : "变更字段");
    if ("before" in obj || "after" in obj) {
      return {
        label,
        before: obj.before === null || obj.before === undefined || obj.before === "" ? "无" : String(obj.before),
        after: obj.after === null || obj.after === undefined || obj.after === "" ? "无" : String(obj.after),
      };
    }
    return { label, text: JSON.stringify(obj) };
  }
  return { label: "变更项", text: String(entry ?? "") };
}

export const AgentPermissionsPanel: React.FC<AgentPermissionsPanelProps> = ({
  authInfo,
  onPolicyUpdated,
}) => {
  const { actor } = useSession();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [myPerms, setMyPerms] = useState<AgentMyPermissionsData | null>(null);
  const [policyMatrix, setPolicyMatrix] = useState<AgentPolicyMatrixData | null>(null);
  const [primaryTab, setPrimaryTab] = useState<"policy" | "connector">("policy");
  const [adminViewTab, setAdminViewTab] = useState<"manage" | "self">("manage");

  // External agent connector state (available to both regular employees and admins)
  const [connectorLoading, setConnectorLoading] = useState(false);
  const [connectorError, setConnectorError] = useState("");
  const [connectorTokensData, setConnectorTokensData] = useState<AgentConnectorTokensData | null>(null);
  const [connectorConfirmations, setConnectorConfirmations] = useState<AgentConnectorConfirmationItem[]>([]);
  const [connectorAuditLogs, setConnectorAuditLogs] = useState<AgentConnectorAuditLog[]>([]);
  const [tokenNameInput, setTokenNameInput] = useState("");
  const [tokenClientHint, setTokenClientHint] = useState<string>("antigravity");
  const [tokenExpiresInDays, setTokenExpiresInDays] = useState<number>(30);
  const [tokenPermissionMode, setTokenPermissionMode] = useState<"readonly" | "draft">("readonly");
  const [createTokenBusy, setCreateTokenBusy] = useState(false);
  const [issuedTokenResult, setIssuedTokenResult] = useState<AgentConnectorTokenIssueResult | null>(null);
  const [tokenFeedback, setTokenFeedback] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [revokingConfirmTokenId, setRevokingConfirmTokenId] = useState<string | null>(null);
  const [revokeBusyTokenId, setRevokeBusyTokenId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string>("");
  const [confirmDecisionNoteById, setConfirmDecisionNoteById] = useState<Record<string, string>>({});
  const [confirmBusyId, setConfirmBusyId] = useState<string | null>(null);
  const [confirmFeedback, setConfirmFeedback] = useState<{ type: "ok" | "warn" | "err"; text: string } | null>(null);

  // Admin editor state
  const [selectedRoleKey, setSelectedRoleKey] = useState<string>("");
  const [draftCanExport, setDraftCanExport] = useState(false);
  const [draftAllowSanitizedLlm, setDraftAllowSanitizedLlm] = useState(false);
  const [draftWarehousesText, setDraftWarehousesText] = useState("");
  const [draftBlockedFields, setDraftBlockedFields] = useState<string[]>([]);
  const [draftToolOverrides, setDraftToolOverrides] = useState<Record<string, AgentRoleToolOverride>>({});
  const [changeNote, setChangeNote] = useState("");
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveMsg, setSaveMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Filters
  const [batchFilter, setBatchFilter] = useState<string>("ALL");
  const [riskFilter, setRiskFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<"ALL" | "ALLOWED" | "DENIED">("ALL");
  const [searchKeyword, setSearchKeyword] = useState("");

  const syncDraftFromRole = useCallback((rolePolicy: AgentRolePolicy, catalog: AgentToolCatalogItem[]) => {
    setDraftCanExport(Boolean(rolePolicy.canExport));
    setDraftAllowSanitizedLlm(Boolean(rolePolicy.allowSanitizedLlm));
    setDraftWarehousesText((rolePolicy.allowedWarehouses || []).join("，"));
    setDraftBlockedFields(Array.isArray(rolePolicy.blockedFields) ? [...rolePolicy.blockedFields] : []);
    const nextOverrides: Record<string, AgentRoleToolOverride> = {};
    for (const tool of catalog) {
      const existing = rolePolicy.toolOverrides?.[tool.toolId];
      const erpAllowed = isRoleAllowedByErp(tool, rolePolicy);
      nextOverrides[tool.toolId] = {
        enabled: erpAllowed ? (existing ? Boolean(existing.enabled) : true) : false,
        requireConfirm: erpAllowed ? Boolean(existing?.requireConfirm) : false,
        dataScopeNote: erpAllowed ? String(existing?.dataScopeNote || "") : "",
      };
    }
    setDraftToolOverrides(nextOverrides);
    setChangeNote("");
  }, []);

  const loadData = useCallback(
    async (preserveRoleKey?: string) => {
      setLoading(true);
      setLoadError("");
      try {
        const me = await apiClient.getMyAgentPermissions(actor);
        setMyPerms(me);
        if (me.isAdmin) {
          try {
            const matrix = await apiClient.getAgentPermissionPolicy(actor);
            setPolicyMatrix(matrix);
            const sortedAll = [...matrix.roles].sort((a, b) => getRoleSortIndex(a) - getRoleSortIndex(b));
            const activeOnly = sortedAll.filter((r) => isActiveEnterpriseRole(r));
            const sorted = activeOnly.length > 0 ? activeOnly : sortedAll;
            const preferredKey = preserveRoleKey || selectedRoleKey;
            const target = sorted.find((r) => getRoleKey(r) === preferredKey) || sorted[0] || null;
            if (target) {
              const key = getRoleKey(target);
              setSelectedRoleKey(key);
              syncDraftFromRole(target, matrix.catalog);
            }
          } catch (policyErr) {
            setPolicyMatrix(null);
            setLoadError(
              policyErr instanceof Error ? policyErr.message : "加载管理员策略矩阵失败，已回退至本人只读视图。",
            );
          }
        } else {
          setPolicyMatrix(null);
        }
      } catch (err) {
        setMyPerms(null);
        setPolicyMatrix(null);
        setLoadError(err instanceof Error ? err.message : "无法读取 Agent 权限配置，请稍后重试。");
      } finally {
        setLoading(false);
      }
    },
    [actor, selectedRoleKey, syncDraftFromRole],
  );

  const loadConnectorData = useCallback(async () => {
    setConnectorLoading(true);
    setConnectorError("");
    try {
      const [tokensRes, confirmationsRes, auditRes] = await Promise.all([
        apiClient.listConnectorTokens(actor),
        apiClient.listConnectorConfirmations(actor),
        apiClient.listConnectorAuditLogs(actor, 50),
      ]);
      setConnectorTokensData(tokensRes);
      setConnectorConfirmations(confirmationsRes || []);
      setConnectorAuditLogs(auditRes || []);
    } catch (err) {
      setConnectorError(err instanceof Error ? err.message : "读取外部智能体连接器信息失败，请稍后重试。");
    } finally {
      setConnectorLoading(false);
    }
  }, [actor]);

  useEffect(() => {
    setSaveMsg(null);
    setTokenFeedback(null);
    setConfirmFeedback(null);
    setIssuedTokenResult(null);
    setRevokingConfirmTokenId(null);
    setAdminViewTab("manage");
    void loadData();
    void loadConnectorData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actor]);

  const handleCopy = useCallback(async (key: string, text: string) => {
    const ok = await copyTextToClipboard(text);
    if (ok) {
      setCopiedKey(key);
      window.setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? "" : prev));
      }, 2000);
    }
  }, []);

  const handleCreateConnectorToken = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = tokenNameInput.trim();
    if (!cleanName) {
      setTokenFeedback({ type: "err", text: "请先填写令牌名称，便于区分不同外部智能体设备。" });
      return;
    }
    setCreateTokenBusy(true);
    setTokenFeedback(null);
    try {
      const allowDraft = tokenPermissionMode === "draft";
      const result = await apiClient.createConnectorToken(
        {
          name: cleanName,
          clientHint: tokenClientHint,
          expiresInDays: tokenExpiresInDays,
          readOnly: !allowDraft,
          allowDraftRequest: allowDraft,
        },
        actor,
      );
      setIssuedTokenResult(result);
      setTokenNameInput("");
      setTokenFeedback({
        type: "ok",
        text: `已成功签发令牌「${result.token.name}」，请立即复制下方一次性明文与配置片段。`,
      });
      await loadConnectorData();
    } catch (err) {
      setTokenFeedback({
        type: "err",
        text: err instanceof Error ? err.message : "创建连接令牌失败，请检查账号权限或稍后重试。",
      });
    } finally {
      setCreateTokenBusy(false);
    }
  };

  const handleRevokeConnectorToken = async (tokenId: string, tokenName: string) => {
    setRevokeBusyTokenId(tokenId);
    setTokenFeedback(null);
    try {
      await apiClient.revokeConnectorToken(tokenId, actor);
      setRevokingConfirmTokenId(null);
      setTokenFeedback({
        type: "ok",
        text: `已吊销令牌「${tokenName}」，该令牌已立即失效。`,
      });
      await loadConnectorData();
    } catch (err) {
      setTokenFeedback({
        type: "err",
        text: err instanceof Error ? err.message : "吊销令牌失败，请稍后重试。",
      });
    } finally {
      setRevokeBusyTokenId(null);
    }
  };

  const handleDecideConnectorConfirmation = async (
    item: AgentConnectorConfirmationItem,
    decision: "confirm" | "cancel",
  ) => {
    setConfirmBusyId(item.confirmationId);
    setConfirmFeedback(null);
    try {
      const note = (confirmDecisionNoteById[item.confirmationId] || "").trim() || undefined;
      const res = await apiClient.decideAgentConfirmation(
        item.confirmationId,
        { decision, note },
        actor,
      );
      if (decision === "cancel") {
        setConfirmFeedback({
          type: "ok",
          text: res.message || "已拒绝该外部草稿申请，ERP 零写入。",
        });
      } else if (res.readBackVerified === true && Boolean(res.docId)) {
        setConfirmFeedback({
          type: "ok",
          text: `已保存草稿，单号：${res.docId}（已通过 ERP 原生回读核验）。`,
        });
      } else {
        setConfirmFeedback({
          type: "warn",
          text: "写入结果待核实：服务端尚未返回已通过 ERP 原生回读核验的单号，请前往原 ERP 单据列表核查，切勿重复确认。",
        });
      }
      await loadConnectorData();
      await onPolicyUpdated?.();
    } catch (err) {
      setConfirmFeedback({
        type: "err",
        text: err instanceof Error ? err.message : "处理外部草稿确认失败，请稍后重试。",
      });
    } finally {
      setConfirmBusyId(null);
    }
  };

  const sortedRoles = useMemo(() => {
    if (!policyMatrix) return [];
    const all = [...policyMatrix.roles].sort((a, b) => getRoleSortIndex(a) - getRoleSortIndex(b));
    const activeOnly = all.filter((r) => isActiveEnterpriseRole(r));
    return activeOnly.length > 0 ? activeOnly : all;
  }, [policyMatrix]);

  const toolNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    if (policyMatrix) {
      for (const t of policyMatrix.catalog) map[t.toolId] = t.zhName;
    }
    if (myPerms) {
      for (const t of myPerms.tools) map[t.toolId] = t.zhName;
    }
    return map;
  }, [policyMatrix, myPerms]);

  const selectedRolePolicy = useMemo(() => {
    if (!sortedRoles.length) return null;
    return sortedRoles.find((r) => getRoleKey(r) === selectedRoleKey) || sortedRoles[0];
  }, [sortedRoles, selectedRoleKey]);

  const handleSelectRoleTab = (rolePolicy: AgentRolePolicy) => {
    const key = getRoleKey(rolePolicy);
    setSelectedRoleKey(key);
    setSaveMsg(null);
    if (policyMatrix) {
      syncDraftFromRole(rolePolicy, policyMatrix.catalog);
    }
  };

  const allSensitiveFieldOptions = useMemo(() => {
    const set = new Set<string>(PRESET_SENSITIVE_FIELDS);
    if (policyMatrix) {
      for (const tool of policyMatrix.catalog) {
        for (const f of tool.sensitiveFields || []) {
          if (f) set.add(f);
        }
      }
    }
    for (const f of draftBlockedFields) {
      if (f) set.add(f);
    }
    return Array.from(set);
  }, [policyMatrix, draftBlockedFields]);

  const toggleBlockedField = (fieldKey: string) => {
    setDraftBlockedFields((prev) =>
      prev.includes(fieldKey) ? prev.filter((item) => item !== fieldKey) : [...prev, fieldKey],
    );
  };

  const updateToolOverride = (toolId: string, patch: Partial<AgentRoleToolOverride>) => {
    setDraftToolOverrides((prev) => ({
      ...prev,
      [toolId]: {
        enabled: prev[toolId]?.enabled ?? true,
        requireConfirm: prev[toolId]?.requireConfirm ?? false,
        dataScopeNote: prev[toolId]?.dataScopeNote ?? "",
        ...patch,
      },
    }));
  };

  const handleSaveRolePolicy = async () => {
    if (!selectedRolePolicy || !policyMatrix) return;
    const roleKey = getRoleKey(selectedRolePolicy);
    setSaveBusy(true);
    setSaveMsg(null);
    try {
      const sanitizedOverrides: Record<string, AgentRoleToolOverride> = {};
      for (const tool of policyMatrix.catalog) {
        const erpAllowed = isRoleAllowedByErp(tool, selectedRolePolicy);
        const cur = draftToolOverrides[tool.toolId];
        const existedBefore = Boolean(selectedRolePolicy.toolOverrides && tool.toolId in selectedRolePolicy.toolOverrides);
        if (!erpAllowed) continue;
        const enabled = cur ? Boolean(cur.enabled) : true;
        const requireConfirm = cur ? Boolean(cur.requireConfirm) : false;
        const dataScopeNote = cur ? String(cur.dataScopeNote || "").trim() : "";
        if (!enabled || requireConfirm || dataScopeNote !== "" || existedBefore) {
          sanitizedOverrides[tool.toolId] = {
            enabled,
            requireConfirm,
            dataScopeNote,
          };
        }
      }

      const res = await apiClient.updateAgentRolePermissionPolicy(
        roleKey,
        {
          canExport: draftCanExport,
          allowSanitizedLlm: draftAllowSanitizedLlm,
          allowedWarehouses: parseWarehouseInput(draftWarehousesText),
          blockedFields: draftBlockedFields,
          toolOverrides: sanitizedOverrides,
          note: changeNote.trim() || undefined,
        },
        actor,
      );

      await loadData(roleKey);
      await onPolicyUpdated?.();
      setSaveMsg({
        type: "ok",
        text: `已保存「${selectedRolePolicy.zhLabel || formatRoleName(roleKey)}」岗位策略（当前策略版本 v${res.policyVersion}），撤权或收紧配置已即时生效。`,
      });
    } catch (err) {
      setSaveMsg({
        type: "err",
        text: err instanceof Error ? err.message : "保存岗位策略失败，请检查权限或参数后重试。",
      });
    } finally {
      setSaveBusy(false);
    }
  };

  const actorSnapshot = myPerms?.actor || authInfo;
  const effectiveRoles = useMemo(() => {
    if (!actorSnapshot) return [];
    const source =
      actorSnapshot.canonicalRoles && actorSnapshot.canonicalRoles.length > 0
        ? actorSnapshot.canonicalRoles
        : actorSnapshot.roles || [];
    return Array.from(new Set(source.filter((r) => Boolean(r) && r !== "unmapped")));
  }, [actorSnapshot]);

  const isUnmappedAccount = Boolean(
    actorSnapshot && (effectiveRoles.length === 0 || (actorSnapshot.role === "unmapped" && effectiveRoles.length === 0)),
  );

  const filteredCatalog = useMemo(() => {
    if (!policyMatrix) return [];
    const kw = searchKeyword.trim().toLowerCase();
    return policyMatrix.catalog.filter((tool) => {
      if (batchFilter !== "ALL" && tool.batch !== batchFilter) return false;
      if (riskFilter !== "ALL" && tool.riskLevel !== riskFilter) return false;
      if (kw) {
        const hay = `${tool.zhName} ${tool.toolId} ${tool.description} ${tool.dataSource}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [policyMatrix, batchFilter, riskFilter, searchKeyword]);

  const filteredMyTools = useMemo(() => {
    if (!myPerms) return [];
    const kw = searchKeyword.trim().toLowerCase();
    return myPerms.tools.filter((tool) => {
      if (batchFilter !== "ALL" && tool.batch !== batchFilter) return false;
      if (riskFilter !== "ALL" && tool.riskLevel !== riskFilter) return false;
      if (statusFilter === "ALLOWED" && !tool.effectiveAllowed) return false;
      if (statusFilter === "DENIED" && tool.effectiveAllowed) return false;
      if (kw) {
        const hay = `${tool.zhName} ${tool.toolId} ${tool.description} ${tool.dataSource} ${tool.denialReason}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [myPerms, batchFilter, riskFilter, statusFilter, searchKeyword]);

  const l4Actions = useMemo(() => {
    if (myPerms?.l4NativeOnly && myPerms.l4NativeOnly.length > 0) return myPerms.l4NativeOnly;
    if (policyMatrix?.l4NativeOnly && policyMatrix.l4NativeOnly.length > 0) return policyMatrix.l4NativeOnly;
    return DEFAULT_L4_ACTIONS;
  }, [myPerms, policyMatrix]);

  const parsedDraftWarehouses = useMemo(() => parseWarehouseInput(draftWarehousesText), [draftWarehousesText]);
  const isAdmin = Boolean(myPerms?.isAdmin);
  const connectorIsAdmin = Boolean(connectorTokensData?.isAdmin || isAdmin);
  const currentOperator = actorSnapshot?.operator || actor.operator;
  const showAdminManageView = primaryTab === "policy" && isAdmin && Boolean(policyMatrix) && adminViewTab === "manage";

  const connectorEndpoints = useMemo(() => {
    const rawMcpPath = issuedTokenResult?.mcpEndpointPath || connectorTokensData?.mcpEndpointPath || "/mcp";
    const rawOpenApiPath =
      issuedTokenResult?.openApiBasePath || connectorTokensData?.openApiBasePath || "/api/connector/v1";
    const mcpPath = rawMcpPath.startsWith("/") ? rawMcpPath : `/${rawMcpPath}`;
    const openApiPath = rawOpenApiPath.startsWith("/") ? rawOpenApiPath : `/${rawOpenApiPath}`;
    const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:8096";
    const apiBase = getApiBase();
    const sameOriginMcpUrl = `${origin}${apiBase}${mcpPath}`;
    const sameOriginOpenApiUrl = `${origin}${apiBase}${openApiPath}`;
    const directLocalMcpUrl = `http://localhost:8096${mcpPath}`;
    const isHttpsOrigin = origin.startsWith("https://");
    const recommendedMcpUrl = isHttpsOrigin || !apiBase ? sameOriginMcpUrl : directLocalMcpUrl;
    return {
      mcpPath,
      openApiPath,
      sameOriginMcpUrl,
      sameOriginOpenApiUrl,
      directLocalMcpUrl,
      recommendedMcpUrl,
      hasSeparateProxy: sameOriginMcpUrl !== directLocalMcpUrl,
    };
  }, [connectorTokensData, issuedTokenResult]);

  const issuedMcpJsonSnippet = useMemo(() => {
    if (!issuedTokenResult) return "";
    return JSON.stringify(
      {
        mcpServers: {
          "hardware-erp": {
            url: connectorEndpoints.recommendedMcpUrl,
            headers: {
              Authorization: `Bearer ${issuedTokenResult.plainToken}`,
            },
          },
        },
      },
      null,
      2,
    );
  }, [connectorEndpoints.recommendedMcpUrl, issuedTokenResult]);

  const sortedConnectorConfirmations = useMemo(() => {
    return [...connectorConfirmations].sort((a, b) => {
      const aPending = a.status === "pending" ? 0 : 1;
      const bPending = b.status === "pending" ? 0 : 1;
      if (aPending !== bPending) return aPending - bPending;
      return String(b.createdAt || "").localeCompare(String(a.createdAt || ""));
    });
  }, [connectorConfirmations]);

  const pendingConnectorConfirmCount = useMemo(
    () => connectorConfirmations.filter((item) => item.status === "pending").length,
    [connectorConfirmations],
  );

  return (
    <div className="perm-page">
      {/* 1. 顶部身份与策略摘要卡 */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>设置 → Agent 权限与自动化</h2>
            <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 3 }}>
              四维权限交集：ERP 原生岗位权限 × 管理员工具策略 × 当前单据/资料范围 × 本次任务授权（绝不授予 ERP 原本无权的动作）
            </div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {myPerms && (
              <span className="badge brand">当前策略版本：v{myPerms.policyVersion}</span>
            )}
            {primaryTab === "policy" && isAdmin && policyMatrix && (
              <div className="perm-view-switch">
                <button
                  type="button"
                  className={`canvas-tab-pill ${adminViewTab === "manage" ? "active" : ""}`}
                  onClick={() => setAdminViewTab("manage")}
                >
                  管理员策略配置
                </button>
                <button
                  type="button"
                  className={`canvas-tab-pill ${adminViewTab === "self" ? "active" : ""}`}
                  onClick={() => setAdminViewTab("self")}
                >
                  预览本人有效能力
                </button>
              </div>
            )}
            <button
              type="button"
              className="btn"
              onClick={() => {
                void loadData();
                void loadConnectorData();
              }}
              disabled={loading || connectorLoading}
            >
              {loading || connectorLoading ? "正在读取..." : "刷新权限状态"}
            </button>
          </div>
        </div>

        <div className="panel-body">
          {loadError && (
            <div className="alert-box err" style={{ marginBottom: 14 }}>
              {loadError}
            </div>
          )}

          {isUnmappedAccount && (
            <div className="alert-box err" style={{ marginBottom: 14, fontWeight: 600 }}>
              当前账号未映射任何 ERP 业务角色，默认无业务能力。请联系系统管理员在 ERP 角色管理中分配对应业务岗位后再使用智能助手。
            </div>
          )}

          <div className="perm-summary-grid">
            <div className="meta-box">
              <div className="label">当前登录账号</div>
              <div className="value">
                {actorSnapshot?.displayName || formatOperatorName(actorSnapshot?.operator || actor.operator)}
              </div>
              <div className="sub-en">{actorSnapshot?.operator || actor.operator}</div>
            </div>

            <div className="meta-box">
              <div className="label">有效业务角色（多角色逐项授权）</div>
              <div className="tag-strip" style={{ marginTop: 6 }}>
                {effectiveRoles.length > 0 ? (
                  effectiveRoles.map((roleCode) => (
                    <span
                      key={roleCode}
                      className="badge brand"
                      title={ENTERPRISE_ROLE_SUBTITLES[roleCode] || undefined}
                    >
                      {formatRoleName(roleCode)}
                    </span>
                  ))
                ) : (
                  <span className="badge danger">未映射任何业务角色</span>
                )}
                {isAdmin && <span className="badge ok">权限管理员</span>}
              </div>
            </div>

            <div className="meta-box">
              <div className="label">会话鉴权模式</div>
              <div className="tag-strip" style={{ marginTop: 6 }}>
                <span
                  className={`badge ${actorSnapshot?.authMode === "erpnext_session" ? "ok" : "brand"}`}
                >
                  {formatAuthMode(actorSnapshot?.authMode || "synthetic_demo")}
                </span>
              </div>
              <div className="sub-en">
                {actorSnapshot?.authMode === "erpnext_session"
                  ? "后端强校验真实 ERP 会话，拒绝任何伪造头"
                  : "本机演练态，可切换身份测试隔离效果"}
              </div>
            </div>

            <div className="meta-box">
              <div className="label">数据范围（公司 / 仓库）</div>
              <div className="value" style={{ fontSize: 12.8 }}>
                公司：{formatScopeText(actorSnapshot?.scopes?.companies, "全部已授权公司", "无授权公司")}
              </div>
              <div className="sub-en">
                仓库：{formatScopeText(actorSnapshot?.scopes?.warehouses, "跟随 ERP 原生仓库授权", "无授权仓库")}
              </div>
            </div>

            <div className="meta-box">
              <div className="label">本人有效工具覆盖</div>
              <div className="value">
                {myPerms
                  ? `${myPerms.summary.permittedToolsCount} 项可用 / 共 ${myPerms.summary.totalCatalogTools} 项`
                  : "读取中..."}
              </div>
              <div className="sub-en">
                {myPerms ? `当前批次已启用 ${myPerms.summary.enabledInCurrentBatch} 项候选工具` : "-"}
              </div>
            </div>

            <div className="meta-box">
              <div className="label">导出权限与脱敏模型传递</div>
              <div className="tag-strip" style={{ marginTop: 6 }}>
                <span className={`badge ${myPerms?.summary.canExport ? "ok" : "danger"}`}>
                  {myPerms?.summary.canExport ? "允许导出文件" : "禁止导出文件"}
                </span>
                <span className={`badge ${myPerms?.summary.allowSanitizedLlm ? "ok" : "warn"}`}>
                  {myPerms?.summary.allowSanitizedLlm ? "允许传递脱敏内容" : "禁止外部模型传参"}
                </span>
              </div>
            </div>
          </div>

          {/* 一级功能分区切换：岗位权限与工具策略 | 外部智能体连接器 */}
          <div className="perm-primary-tabs" role="tablist" aria-label="权限与连接器分区切换">
            <button
              type="button"
              role="tab"
              aria-selected={primaryTab === "policy"}
              className={`perm-primary-tab ${primaryTab === "policy" ? "active" : ""}`}
              onClick={() => setPrimaryTab("policy")}
            >
              <span>岗位权限与工具策略</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={primaryTab === "connector"}
              className={`perm-primary-tab ${primaryTab === "connector" ? "active" : ""}`}
              onClick={() => {
                setPrimaryTab("connector");
                void loadConnectorData();
              }}
            >
              <span>外部智能体连接器</span>
              {pendingConnectorConfirmCount > 0 && (
                <span className="badge warn">待确认 {pendingConnectorConfirmCount}</span>
              )}
            </button>
          </div>
        </div>
      </section>

      {/* 1.5 外部智能体连接器治理分区（普通员工可管理本人令牌/草稿确认/审计，管理员可治理全员） */}
      {primaryTab === "connector" && (
        <>
          {connectorError && <div className="alert-box err">{connectorError}</div>}

          {/* 连接器地址与接入提示卡 */}
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>外部智能体连接器地址与接入说明</h2>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                  支持标准 MCP 协议与受控 OpenAPI 接口接入外部智能体，全程沿用当前账号实时 ERP 岗位权限。
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span className="badge brand">
                  {formatConnectorErpMode(connectorTokensData?.erpMode)}
                </span>
                <span className="badge ok">
                  {connectorIsAdmin ? "管理员全员治理视图" : "个人令牌与确认视图"}
                </span>
              </div>
            </div>

            <div className="panel-body">
              <div className="connector-endpoint-grid">
                <div className="connector-endpoint-box">
                  <div className="connector-field-label">本机直连 MCP 地址（推荐本机外部智能体使用）</div>
                  <div className="connector-endpoint-row">
                    <code className="connector-endpoint-code">{connectorEndpoints.directLocalMcpUrl}</code>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "5px 10px", fontSize: 12, whiteSpace: "nowrap" }}
                      onClick={() => void handleCopy("mcp_local", connectorEndpoints.directLocalMcpUrl)}
                    >
                      {copiedKey === "mcp_local" ? "已复制" : "复制地址"}
                    </button>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    服务相对路径：<code>{connectorEndpoints.mcpPath}</code>
                  </div>
                </div>

                <div className="connector-endpoint-box">
                  <div className="connector-field-label">当前站点同源 MCP 路径</div>
                  <div className="connector-endpoint-row">
                    <code className="connector-endpoint-code">{connectorEndpoints.sameOriginMcpUrl}</code>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "5px 10px", fontSize: 12, whiteSpace: "nowrap" }}
                      onClick={() => void handleCopy("mcp_same_origin", connectorEndpoints.sameOriginMcpUrl)}
                    >
                      {copiedKey === "mcp_same_origin" ? "已复制" : "复制地址"}
                    </button>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    OpenAPI 基础路径：<code>{connectorEndpoints.openApiPath}</code>
                  </div>
                </div>
              </div>

              <div className="connector-security-strip">
                <div>
                  <strong>公网部署提醒：</strong>
                  上线公网部署时，请务必通过 HTTPS 反向代理访问连接器地址，切勿在明文 HTTP 公网环境传递访问令牌。
                </div>
                <div style={{ marginTop: 4 }}>
                  <strong>安全与权限边界：</strong>
                  个人令牌绑定当前 ERP 账号实时权限（不默认隐藏您岗位可见的业务字段，仅始终屏蔽系统凭据及管理员显式配置的岗位屏蔽字段）；
                  L3 草稿申请必须由本人在本页确认后才会落单并经 ERP 原生回读核验；
                  L4 业务审批、正式提交、收发货过账、付款、删除与权限变更永不对外开放。
                </div>
              </div>
            </div>
          </section>

          {/* 个人连接令牌管理区 */}
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>{connectorIsAdmin ? "外部连接令牌管理（全员视图）" : "我的个人连接令牌"}</h2>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                  {connectorIsAdmin
                    ? "您可签发本人令牌，并可查看与吊销任意员工的外部智能体连接令牌。"
                    : "您可以按需创建或随时吊销本人的外部智能体令牌，数据库仅保存不可逆摘要。"}
                </div>
              </div>
              <span className="badge">
                共 {connectorTokensData?.tokens?.length || 0} 个令牌
              </span>
            </div>

            <div className="panel-body" style={{ display: "grid", gap: 16 }}>
              {/* 创建表单 */}
              <form
                onSubmit={(e) => void handleCreateConnectorToken(e)}
                style={{
                  border: "1px solid var(--border-subtle)",
                  borderRadius: "var(--radius-md)",
                  background: "var(--bg-subtle)",
                  padding: "14px 16px",
                  display: "grid",
                  gap: 12,
                }}
              >
                <div className="perm-section-title">签发新的个人连接令牌</div>
                <div className="connector-form-grid">
                  <div className="connector-field">
                    <label className="connector-field-label" htmlFor="connector-token-name">
                      令牌名称
                    </label>
                    <input
                      id="connector-token-name"
                      className="inline-input"
                      placeholder="例如：我的 Antigravity、WorkBuddy 办公"
                      value={tokenNameInput}
                      onChange={(e) => setTokenNameInput(e.target.value)}
                    />
                  </div>

                  <div className="connector-field">
                    <label className="connector-field-label" htmlFor="connector-client-hint">
                      客户端类型
                    </label>
                    <select
                      id="connector-client-hint"
                      className="inline-input"
                      value={tokenClientHint}
                      onChange={(e) => setTokenClientHint(e.target.value)}
                    >
                      {CONNECTOR_CLIENT_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="connector-field">
                    <label className="connector-field-label" htmlFor="connector-expiry-days">
                      令牌有效期
                    </label>
                    <select
                      id="connector-expiry-days"
                      className="inline-input"
                      value={tokenExpiresInDays}
                      onChange={(e) => setTokenExpiresInDays(Number(e.target.value))}
                    >
                      {CONNECTOR_EXPIRY_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="connector-field">
                  <div className="connector-field-label">权限模式</div>
                  <div className="connector-mode-group">
                    <label
                      className={`connector-mode-option ${tokenPermissionMode === "readonly" ? "selected" : ""}`}
                    >
                      <input
                        type="radio"
                        name="connector-permission-mode"
                        checked={tokenPermissionMode === "readonly"}
                        onChange={() => setTokenPermissionMode("readonly")}
                      />
                      <div>
                        <div style={{ fontWeight: 600, fontSize: 13 }}>仅只读与分析（推荐）</div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                          仅允许外部智能体查询授权单据、库存、报表与执行内存分析，禁止发起任何草稿申请。
                        </div>
                      </div>
                    </label>

                    <label
                      className={`connector-mode-option ${tokenPermissionMode === "draft" ? "selected" : ""}`}
                    >
                      <input
                        type="radio"
                        name="connector-permission-mode"
                        checked={tokenPermissionMode === "draft"}
                        onChange={() => setTokenPermissionMode("draft")}
                      />
                      <div>
                        <div style={{ fontWeight: 600, fontSize: 13 }}>
                          允许发起草稿确认申请（仍需本人在此确认）
                        </div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                          外部智能体可拟制草稿并提交待确认票据，须您本人在下方点击确认后才会真实写入 ERP 草稿。
                        </div>
                      </div>
                    </label>
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    令牌仅作用于当前账号自身权限范围，随时可一键吊销。
                  </span>
                  <button
                    type="submit"
                    className="btn primary"
                    disabled={createTokenBusy || !tokenNameInput.trim()}
                  >
                    {createTokenBusy ? "正在签发..." : "生成个人连接令牌"}
                  </button>
                </div>
              </form>

              {tokenFeedback && <div className={`alert-box ${tokenFeedback.type}`}>{tokenFeedback.text}</div>}

              {/* 一次性明文展示高亮卡 */}
              {issuedTokenResult && (
                <div className="connector-secret-card" role="alert">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                    <strong style={{ color: "#92400e", fontSize: 13.5 }}>
                      令牌明文仅展示一次，关闭后无法再次查看明文！
                    </strong>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "4px 10px", fontSize: 12 }}
                      onClick={() => setIssuedTokenResult(null)}
                    >
                      我已保存，关闭明文展示
                    </button>
                  </div>

                  {issuedTokenResult.warning && (
                    <div style={{ fontSize: 12.3, color: "#92400e" }}>{issuedTokenResult.warning}</div>
                  )}

                  <div className="connector-field">
                    <div className="connector-field-label">个人访问令牌明文</div>
                    <div className="connector-secret-token-row">
                      <code className="connector-secret-value">{issuedTokenResult.plainToken}</code>
                      <button
                        type="button"
                        className="btn primary"
                        style={{ padding: "6px 12px", fontSize: 12.5 }}
                        onClick={() => void handleCopy("plain_token", issuedTokenResult.plainToken)}
                      >
                        {copiedKey === "plain_token" ? "已复制令牌" : "复制令牌"}
                      </button>
                    </div>
                  </div>

                  <div className="connector-field">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <div className="connector-field-label">即用 MCP JSON 配置片段（可直接粘贴至外部智能体配置）</div>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "4px 10px", fontSize: 12 }}
                        onClick={() => void handleCopy("mcp_json", issuedMcpJsonSnippet)}
                      >
                        {copiedKey === "mcp_json" ? "已复制配置" : "复制配置片段"}
                      </button>
                    </div>
                    <pre className="connector-json-pre">{issuedMcpJsonSnippet}</pre>
                  </div>
                </div>
              )}

              {/* 令牌列表表格 */}
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ minWidth: 165 }}>令牌名称与客户端</th>
                      {connectorIsAdmin && <th style={{ minWidth: 120 }}>归属人</th>}
                      <th style={{ minWidth: 125 }}>令牌前缀</th>
                      <th style={{ minWidth: 120 }}>权限模式</th>
                      <th style={{ minWidth: 95 }}>状态</th>
                      <th style={{ minWidth: 150 }}>最后使用</th>
                      <th style={{ minWidth: 150 }}>到期时间</th>
                      <th style={{ minWidth: 140 }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(connectorTokensData?.tokens || []).map((tok) => {
                      const isRevoked = tok.status !== "active";
                      const isConfirmingRevoke = revokingConfirmTokenId === tok.tokenId;
                      const isRevoking = revokeBusyTokenId === tok.tokenId;
                      return (
                        <tr key={tok.tokenId} className={isRevoked ? "perm-disabled-row" : undefined}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{tok.name}</div>
                            <div className="tag-strip" style={{ marginTop: 4 }}>
                              <span className="meta-tag">{formatConnectorClientHint(tok.clientHint)}</span>
                              {tok.rateLimitPerMin > 0 && (
                                <span className="meta-tag">限流 {tok.rateLimitPerMin} 次/分</span>
                              )}
                            </div>
                          </td>
                          {connectorIsAdmin && (
                            <td style={{ whiteSpace: "nowrap" }}>
                              <div>{tok.ownerDisplayName || formatOperatorName(tok.ownerOperator)}</div>
                              <div className="sub-en">{tok.ownerOperator}</div>
                            </td>
                          )}
                          <td>
                            <code style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{tok.tokenPrefix}</code>
                          </td>
                          <td>
                            {tok.allowDraftRequest && !tok.readOnly ? (
                              <span className="badge warn">允许草稿申请</span>
                            ) : (
                              <span className="badge brand">仅只读</span>
                            )}
                          </td>
                          <td>
                            <span className={`badge ${tok.status === "active" ? "ok" : "danger"}`}>
                              {formatConnectorTokenStatus(tok.status)}
                            </span>
                            {tok.revokedAt && (
                              <div className="sub-en" style={{ marginTop: 3 }}>
                                {tok.revokedBy ? `${formatOperatorName(tok.revokedBy)}吊销` : "已吊销"}
                              </div>
                            )}
                          </td>
                          <td style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                            {tok.lastUsedAt ? formatLocalDateTime(tok.lastUsedAt) : "尚未使用"}
                          </td>
                          <td style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                            {formatLocalDateTime(tok.expiresAt)}
                          </td>
                          <td>
                            {isRevoked ? (
                              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>已失效</span>
                            ) : isConfirmingRevoke ? (
                              <div className="connector-inline-confirm">
                                <button
                                  type="button"
                                  className="btn danger"
                                  style={{ padding: "4px 9px", fontSize: 12 }}
                                  disabled={isRevoking}
                                  onClick={() => void handleRevokeConnectorToken(tok.tokenId, tok.name)}
                                >
                                  {isRevoking ? "吊销中..." : "确认"}
                                </button>
                                <button
                                  type="button"
                                  className="btn"
                                  style={{ padding: "4px 9px", fontSize: 12 }}
                                  disabled={isRevoking}
                                  onClick={() => setRevokingConfirmTokenId(null)}
                                >
                                  取消
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                className="btn danger"
                                style={{ padding: "4px 10px", fontSize: 12 }}
                                onClick={() => setRevokingConfirmTokenId(tok.tokenId)}
                              >
                                吊销
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {(connectorTokensData?.tokens || []).length === 0 && (
                      <tr>
                        <td
                          colSpan={connectorIsAdmin ? 8 : 7}
                          style={{ textAlign: "center", color: "var(--text-muted)", padding: 24 }}
                        >
                          {connectorLoading
                            ? "正在加载连接令牌..."
                            : "暂未创建外部智能体连接令牌，可在上方表单生成个人访问令牌。"}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          {/* 外部智能体发起的待确认草稿区 */}
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>外部智能体发起的待确认草稿</h2>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                  外部智能体无法静默写入 ERP；所有草稿申请均须归属操作人本人在此核对差异后确认保存，并经 ERP 原生回读核验。
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {pendingConnectorConfirmCount > 0 && (
                  <span className="badge warn">待本人确认 {pendingConnectorConfirmCount} 项</span>
                )}
                <span className="badge">共 {sortedConnectorConfirmations.length} 条</span>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  disabled={connectorLoading}
                  onClick={() => void loadConnectorData()}
                >
                  {connectorLoading ? "刷新中..." : "刷新"}
                </button>
              </div>
            </div>

            <div className="panel-body" style={{ display: "grid", gap: 12 }}>
              {confirmFeedback && (
                <div
                  className={`alert-box ${
                    confirmFeedback.type === "err" ? "err" : confirmFeedback.type === "warn" ? "warn" : "ok"
                  }`}
                >
                  {confirmFeedback.text}
                </div>
              )}

              {sortedConnectorConfirmations.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)", padding: "8px 2px" }}>
                  当前暂无外部智能体发起的草稿确认申请。当外部智能体请求创建或修改业务草稿时，会在此列出供您核对。
                </div>
              ) : (
                <div className="connector-confirm-list">
                  {sortedConnectorConfirmations.map((item) => {
                    const isPending = item.status === "pending";
                    const isVerifiedSaved = Boolean(item.readBackVerified === true && item.resultDocId);
                    const isUnverifiedWrite =
                      !isVerifiedSaved &&
                      (item.status === "pending_verification" || item.status === "executed");
                    const isOwner = item.ownerOperator === currentOperator;
                    const isBusy = confirmBusyId === item.confirmationId;
                    const cardStateClass = isPending
                      ? "state-pending"
                      : isVerifiedSaved
                        ? "state-verified"
                        : isUnverifiedWrite
                          ? "state-unverified"
                          : "";
                    const statusBadgeTone = isVerifiedSaved
                      ? "ok"
                      : isPending
                        ? "warn"
                        : isUnverifiedWrite || item.status === "failed"
                          ? "danger"
                          : "brand";

                    return (
                      <div key={item.confirmationId} className={`connector-confirm-card ${cardStateClass}`}>
                        <div className="connector-confirm-header">
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                            <span className={`badge ${statusBadgeTone}`}>
                              {isVerifiedSaved
                                ? "已保存草稿（已回读核验）"
                                : isUnverifiedWrite
                                  ? "写入结果待核实"
                                  : formatConfirmationStatus(item.status)}
                            </span>
                            <strong>
                              {formatConnectorActionLabel(item.action)} · {formatDraftDocType(item.docType)}
                            </strong>
                            {item.targetDocId && (
                              <span className="meta-tag brand">目标原单：{item.targetDocId}</span>
                            )}
                          </div>
                          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                            到期时间：{formatLocalDateTime(item.expiresAt)}
                          </span>
                        </div>

                        <div className="connector-confirm-meta">
                          <span>来源令牌：{item.tokenName || item.tokenId}</span>
                          <span>归属操作人：{formatOperatorName(item.ownerOperator)}</span>
                          <span>草稿版本：第 {item.draftVersion} 版</span>
                          <span>发起时间：{formatLocalDateTime(item.createdAt)}</span>
                        </div>

                        {item.impactSummary && (
                          <div style={{ fontSize: 13, color: "var(--text-primary)", lineHeight: 1.55 }}>
                            <strong>影响摘要：</strong>
                            {item.impactSummary}
                          </div>
                        )}

                        {Array.isArray(item.diff) && item.diff.length > 0 && (
                          <div>
                            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-secondary)", marginBottom: 4 }}>
                              字段变更差异：
                            </div>
                            <ul className="perm-diff-list">
                              {item.diff.map((d, idx) => {
                                const parsed = formatConnectorDiffEntry(d);
                                return (
                                  <li key={`${item.confirmationId}-diff-${idx}`} className="perm-diff-item">
                                    <strong>{parsed.label}：</strong>
                                    {parsed.text !== undefined ? (
                                      <span>{parsed.text}</span>
                                    ) : (
                                      <>
                                        <span className="perm-diff-before">{parsed.before}</span>
                                        <span style={{ margin: "0 4px", color: "var(--text-muted)" }}>→</span>
                                        <span className="perm-diff-after">{parsed.after}</span>
                                      </>
                                    )}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}

                        {/* 严格回读诚实守卫：仅 readBackVerified === true && resultDocId 才显示绿色已保存 */}
                        {isVerifiedSaved && (
                          <div className="alert-box ok" style={{ margin: 0 }}>
                            已保存草稿 · 单号：<strong>{item.resultDocId}</strong>（已通过 ERP 原生回读核验，状态为草稿）
                          </div>
                        )}

                        {isUnverifiedWrite && (
                          <div className="alert-box warn" style={{ margin: 0 }}>
                            待核实警示：尚未收到 ERP 原生回读核验单号，请前往原 ERP 单据列表核实实际状态，切勿重复保存。
                          </div>
                        )}

                        {isPending && (
                          <div className="connector-confirm-actions">
                            {isOwner ? (
                              <>
                                <input
                                  className="inline-input"
                                  style={{ maxWidth: 280 }}
                                  placeholder="可选：填写确认或拒绝备注"
                                  value={confirmDecisionNoteById[item.confirmationId] || ""}
                                  onChange={(e) =>
                                    setConfirmDecisionNoteById((prev) => ({
                                      ...prev,
                                      [item.confirmationId]: e.target.value,
                                    }))
                                  }
                                />
                                <button
                                  type="button"
                                  className="btn primary"
                                  disabled={isBusy}
                                  onClick={() => void handleDecideConnectorConfirmation(item, "confirm")}
                                >
                                  {isBusy ? "正在保存并回读核验..." : "确认保存草稿"}
                                </button>
                                <button
                                  type="button"
                                  className="btn danger"
                                  disabled={isBusy}
                                  onClick={() => void handleDecideConnectorConfirmation(item, "cancel")}
                                >
                                  拒绝
                                </button>
                              </>
                            ) : (
                              <span style={{ fontSize: 12.2, color: "var(--text-muted)" }}>
                                仅归属操作人本人（{formatOperatorName(item.ownerOperator)}）可确认保存或拒绝此申请。
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </section>

          {/* 外联调用审计日志区 */}
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>外联调用审计日志</h2>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                  记录外部智能体通过 MCP 连接器与 OpenAPI 接口发起的每一次受控调用、权限拦截与耗时。
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="badge">{connectorAuditLogs.length} 条记录</span>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  disabled={connectorLoading}
                  onClick={() => void loadConnectorData()}
                >
                  {connectorLoading ? "刷新中..." : "刷新"}
                </button>
              </div>
            </div>

            <div className="panel-body">
              {connectorAuditLogs.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                  暂无外部智能体调用日志。外部客户端使用个人连接令牌访问接口后，将在此实时留痕。
                </div>
              ) : (
                <div className="table-scroll">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th style={{ minWidth: 148 }}>调用时间</th>
                        <th style={{ minWidth: 100 }}>操作人</th>
                        <th style={{ minWidth: 120 }}>令牌名</th>
                        <th style={{ minWidth: 105 }}>协议</th>
                        <th style={{ minWidth: 140 }}>调用动作</th>
                        <th style={{ minWidth: 105 }}>状态</th>
                        <th style={{ minWidth: 200 }}>摘要</th>
                        <th style={{ minWidth: 85, textAlign: "right" }}>耗时（ms）</th>
                      </tr>
                    </thead>
                    <tbody>
                      {connectorAuditLogs.map((log) => {
                        const statusInfo = formatConnectorAuditStatus(log.status);
                        const actionLabel = formatAgentToolName(
                          log.toolId || log.method,
                          "外部受控调用",
                        );
                        return (
                          <tr key={String(log.auditId || log.id)}>
                            <td style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                              {formatLocalDateTime(log.createdAt)}
                            </td>
                            <td style={{ whiteSpace: "nowrap" }}>{formatOperatorName(log.ownerOperator)}</td>
                            <td>{log.tokenName || log.tokenId || "-"}</td>
                            <td style={{ whiteSpace: "nowrap" }}>
                              <span className="meta-tag brand">{formatConnectorProtocol(log.protocol)}</span>
                            </td>
                            <td style={{ fontWeight: 500 }}>{actionLabel}</td>
                            <td style={{ whiteSpace: "nowrap" }}>
                              <span className={`badge ${statusInfo.tone}`}>{statusInfo.text}</span>
                            </td>
                            <td style={{ fontSize: 12.5 }}>{log.summary || "-"}</td>
                            <td style={{ textAlign: "right", fontFamily: "var(--font-mono)", fontSize: 12 }}>
                              {typeof log.durationMs === "number" ? log.durationMs : 0}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        </>
      )}

      {/* 2. 管理员视图：岗位策略配置 + 34 项工具策略表 + 变更记录 */}
      {showAdminManageView && policyMatrix && selectedRolePolicy && (
        <>
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>按岗位配置 Agent 工具与数据边界（管理员视图）</h2>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                  可对岗位收紧范围、禁用工具、屏蔽敏感字段或提高确认要求；ERP 原生无权限的工具不可在此放开。
                </div>
              </div>
              <span className="badge brand">策略版本 v{policyMatrix.policyVersion}</span>
            </div>

            <div className="panel-body" style={{ display: "grid", gap: 18 }}>
              {/* 岗位切换标签页 */}
              <div className="perm-role-tabs" role="tablist" aria-label="业务岗位切换">
                {sortedRoles.map((rolePolicy) => {
                  const key = getRoleKey(rolePolicy);
                  const active = key === getRoleKey(selectedRolePolicy);
                  const subtitle = getRoleSubtitle(rolePolicy);
                  return (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      className={`perm-role-tab ${active ? "active" : ""}`}
                      onClick={() => handleSelectRoleTab(rolePolicy)}
                      style={
                        subtitle
                          ? {
                              display: "inline-flex",
                              flexDirection: "column",
                              alignItems: "flex-start",
                              gap: 2,
                              textAlign: "left",
                            }
                          : undefined
                      }
                    >
                      <span>{rolePolicy.zhLabel || formatRoleName(key)}</span>
                      {subtitle && (
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 400,
                            opacity: active ? 0.85 : 0.78,
                            lineHeight: 1.25,
                          }}
                        >
                          {subtitle}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              {/* 该岗位全局约束区 */}
              <div className="perm-constraints-box">
                <div className="perm-section-title">
                  岗位全局约束 — {selectedRolePolicy.zhLabel || formatRoleName(selectedRolePolicy.canonicalRole)}
                </div>
                {getRoleSubtitle(selectedRolePolicy) && (
                  <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: -6 }}>
                    岗位职责边界：{getRoleSubtitle(selectedRolePolicy)}
                  </div>
                )}

                <div className="perm-constraints-grid">
                  <div className="perm-constraint-card">
                    <div className="perm-switch-row">
                      <div>
                        <div className="perm-switch-title">允许导出业务文件（Excel / PDF）</div>
                        <div className="perm-switch-desc">
                          关闭后，该岗位无法调用导出工具或下载由 Agent 汇总生成的受限报表。
                        </div>
                      </div>
                      <label className="perm-switch">
                        <input
                          type="checkbox"
                          checked={draftCanExport}
                          onChange={(e) => setDraftCanExport(e.target.checked)}
                        />
                        <span className="perm-switch-track" />
                      </label>
                    </div>
                  </div>

                  <div className="perm-constraint-card">
                    <div className="perm-switch-row">
                      <div>
                        <div className="perm-switch-title">允许向已配置大模型传递脱敏业务内容</div>
                        <div className="perm-switch-desc">
                          关闭后，该岗位仅可使用本地确定性规则，不向外部模型发送业务正文。
                        </div>
                      </div>
                      <label className="perm-switch">
                        <input
                          type="checkbox"
                          checked={draftAllowSanitizedLlm}
                          onChange={(e) => setDraftAllowSanitizedLlm(e.target.checked)}
                        />
                        <span className="perm-switch-track" />
                      </label>
                    </div>
                  </div>

                  <div className="perm-constraint-card">
                    <label className="perm-switch-title" htmlFor="perm-warehouses-input">
                      限制访问的仓库（留空代表跟随 ERP 原生授权）
                    </label>
                    <div className="perm-switch-desc" style={{ marginBottom: 8 }}>
                      多个仓库名称用逗号分隔，例如「一号仓，二号仓」；填写后仅允许读取列表内的仓库数据。
                    </div>
                    <input
                      id="perm-warehouses-input"
                      className="inline-input"
                      placeholder="留空则跟随 ERP 原生仓库权限（逗号分隔多个仓库）"
                      value={draftWarehousesText}
                      onChange={(e) => setDraftWarehousesText(e.target.value)}
                    />
                    <div className="tag-strip">
                      {parsedDraftWarehouses.length > 0 ? (
                        parsedDraftWarehouses.map((wh) => (
                          <span key={wh} className="meta-tag brand">
                            仅限：{wh}
                          </span>
                        ))
                      ) : (
                        <span className="meta-tag">当前：跟随 ERP 原生仓库授权</span>
                      )}
                    </div>
                  </div>

                  <div className="perm-constraint-card">
                    <div className="perm-switch-title">隐藏 / 脱敏字段多选</div>
                    <div className="perm-switch-desc" style={{ marginBottom: 8 }}>
                      勾选后的敏感字段将在该岗位的工具返回、模型上下文、前端界面与导出文件中强制隐藏或脱敏。
                    </div>
                    <div className="perm-field-chips">
                      {allSensitiveFieldOptions.map((fieldKey) => {
                        const checked = draftBlockedFields.includes(fieldKey);
                        return (
                          <label
                            key={fieldKey}
                            className={`perm-field-chip ${checked ? "selected" : ""}`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleBlockedField(fieldKey)}
                            />
                            <span>{formatFieldLabel(fieldKey)}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>

              {/* 34 项候选工具筛选栏 */}
              <div className="perm-filter-bar">
                <div className="perm-filter-group">
                  <span className="perm-filter-label">按批次：</span>
                  {(["ALL", "A", "B", "C", "D"] as const).map((b) => (
                    <button
                      key={b}
                      type="button"
                      className={`canvas-tab-pill ${batchFilter === b ? "active" : ""}`}
                      onClick={() => setBatchFilter(b)}
                    >
                      {b === "ALL" ? "全部批次" : `${b} 批`}
                    </button>
                  ))}
                </div>

                <div className="perm-filter-group">
                  <span className="perm-filter-label">按风险：</span>
                  {(["ALL", "L0", "L1", "L2", "L3"] as const).map((lvl) => (
                    <button
                      key={lvl}
                      type="button"
                      className={`canvas-tab-pill ${riskFilter === lvl ? "active" : ""}`}
                      onClick={() => setRiskFilter(lvl)}
                    >
                      {lvl === "ALL" ? "全部等级" : lvl}
                    </button>
                  ))}
                </div>

                <input
                  className="inline-input"
                  style={{ maxWidth: 230, marginLeft: "auto" }}
                  placeholder="搜索中文动作名、标识或用途..."
                  value={searchKeyword}
                  onChange={(e) => setSearchKeyword(e.target.value)}
                />
                <span className="badge">
                  显示 {filteredCatalog.length} / {policyMatrix.catalog.length} 项工具
                </span>
              </div>

              {/* 34 项候选工具策略表 */}
              <div className="table-scroll">
                <table className="data-table perm-table">
                  <thead>
                    <tr>
                      <th style={{ minWidth: 165 }}>动作名称与工具标识</th>
                      <th style={{ minWidth: 155 }}>风险等级与批次</th>
                      <th style={{ minWidth: 240 }}>用途、数据源与约束</th>
                      <th style={{ minWidth: 150 }}>ERP 原生授权</th>
                      <th style={{ minWidth: 270 }}>管理员策略控制</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredCatalog.map((tool) => {
                      const erpAllowed = isRoleAllowedByErp(tool, selectedRolePolicy);
                      const override = draftToolOverrides[tool.toolId] || {
                        enabled: erpAllowed,
                        requireConfirm: false,
                        dataScopeNote: "",
                      };
                      return (
                        <tr key={tool.toolId} className={!erpAllowed ? "perm-disabled-row" : undefined}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{tool.zhName}</div>
                            <div className="perm-tool-id">
                              {tool.toolId} · v{tool.version || "1.0"}
                            </div>
                            <div className="tag-strip">
                              {tool.requiresExportPerm && <span className="meta-tag warn">需导出权限</span>}
                              {tool.retryable && <span className="meta-tag">只读可重试</span>}
                            </div>
                          </td>
                          <td>
                            <div style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-start" }}>
                              <span className={`risk-badge ${riskClass(tool.riskLevel)}`}>
                                {formatRiskLevel(tool.riskLevel)}
                              </span>
                              <span className="meta-tag">{formatBatchLabel(tool.batch)}</span>
                              <span className={`meta-tag ${tool.enabledInBatch ? "ok" : ""}`}>
                                {tool.enabledInBatch ? "当前批次已启用" : "待后续批次开启"}
                              </span>
                            </div>
                          </td>
                          <td>
                            <div style={{ lineHeight: 1.5 }}>{tool.description}</div>
                            <div className="sub-en" style={{ marginTop: 4 }}>
                              数据源：{tool.dataSource || "受控 ERP 业务接口"}
                            </div>
                            {tool.forbiddenConditions && (
                              <div className="sub-en" style={{ color: "#b45309", marginTop: 3 }}>
                                禁用条件：{tool.forbiddenConditions}
                              </div>
                            )}
                            {tool.sensitiveFields && tool.sensitiveFields.length > 0 && (
                              <div className="tag-strip">
                                {tool.sensitiveFields.map((sf) => (
                                  <span key={sf} className="meta-tag warn">
                                    敏感字段：{formatFieldLabel(sf)}
                                  </span>
                                ))}
                              </div>
                            )}
                          </td>
                          <td>
                            {erpAllowed ? (
                              <span className="badge ok">ERP 原生有权</span>
                            ) : (
                              <div style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-start" }}>
                                <span className="badge danger">ERP 原生无权限</span>
                                <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                                  不可在此放开，须在 ERP 角色权限管理调整
                                </span>
                              </div>
                            )}
                          </td>
                          <td>
                            {!erpAllowed ? (
                              <div className="perm-control-locked">
                                <label className="perm-switch disabled" aria-disabled="true">
                                  <input type="checkbox" checked={false} disabled readOnly />
                                  <span className="perm-switch-track" />
                                </label>
                                <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                                  ERP 原生无权限（不可在此放开）
                                </span>
                              </div>
                            ) : (
                              <div className="perm-control-stack">
                                <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                                  <label className="perm-inline-toggle">
                                    <span className="perm-switch">
                                      <input
                                        type="checkbox"
                                        checked={override.enabled}
                                        onChange={(e) =>
                                          updateToolOverride(tool.toolId, { enabled: e.target.checked })
                                        }
                                      />
                                      <span className="perm-switch-track" />
                                    </span>
                                    <span
                                      style={{
                                        fontSize: 12.5,
                                        fontWeight: 600,
                                        color: override.enabled ? "var(--ok)" : "var(--danger)",
                                      }}
                                    >
                                      {override.enabled ? "允许调用" : "管理员已禁用"}
                                    </span>
                                  </label>

                                  <label className="perm-check-label">
                                    <input
                                      type="checkbox"
                                      checked={override.requireConfirm}
                                      disabled={!override.enabled}
                                      onChange={(e) =>
                                        updateToolOverride(tool.toolId, { requireConfirm: e.target.checked })
                                      }
                                    />
                                    <span>提高确认要求</span>
                                  </label>
                                </div>

                                <input
                                  className="inline-input"
                                  placeholder="可选：填写数据范围备注（如仅限本人客户）"
                                  value={override.dataScopeNote}
                                  disabled={!override.enabled}
                                  onChange={(e) =>
                                    updateToolOverride(tool.toolId, { dataScopeNote: e.target.value })
                                  }
                                />
                              </div>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {filteredCatalog.length === 0 && (
                      <tr>
                        <td colSpan={5} style={{ textAlign: "center", color: "var(--text-muted)", padding: 24 }}>
                          当前筛选条件下无匹配工具，请调整批次、风险等级或搜索词。
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              {/* 保存变更操作栏 */}
              <div className="perm-save-bar">
                <input
                  className="composer-input"
                  style={{ flex: 1, minWidth: 260 }}
                  placeholder="变更说明（选填，例如：收紧销售经办导出权限并屏蔽成本价字段）"
                  value={changeNote}
                  onChange={(e) => setChangeNote(e.target.value)}
                />
                <button
                  type="button"
                  className="btn"
                  disabled={saveBusy}
                  onClick={() => {
                    syncDraftFromRole(selectedRolePolicy, policyMatrix.catalog);
                    setSaveMsg(null);
                  }}
                >
                  重置未保存改动
                </button>
                <button
                  type="button"
                  className="btn primary"
                  disabled={saveBusy}
                  onClick={() => void handleSaveRolePolicy()}
                >
                  {saveBusy
                    ? "保存中..."
                    : `保存「${selectedRolePolicy.zhLabel || formatRoleName(selectedRolePolicy.canonicalRole)}」策略`}
                </button>
              </div>

              {saveMsg && <div className={`alert-box ${saveMsg.type}`}>{saveMsg.text}</div>}
            </div>
          </section>

          {/* 权限变更记录表 */}
          <section className="panel">
            <div className="panel-header">
              <h2>权限策略变更审计记录</h2>
              <span className="badge">{policyMatrix.changeLogs.length} 条记录</span>
            </div>
            <div className="panel-body">
              {policyMatrix.changeLogs.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                  暂无策略变更记录。管理员保存岗位策略后，此处将永久记录版本号、操作人、目标岗位与前后差异。
                </div>
              ) : (
                <div className="table-scroll">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>版本</th>
                        <th>变更时间</th>
                        <th>操作人</th>
                        <th>目标岗位</th>
                        <th>变更摘要</th>
                        <th>前后差异</th>
                      </tr>
                    </thead>
                    <tbody>
                      {policyMatrix.changeLogs.map((log) => (
                        <tr key={log.id}>
                          <td>
                            <span className="badge brand">v{log.policyVersion}</span>
                          </td>
                          <td style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                            {formatLocalDateTime(log.createdAt)}
                          </td>
                          <td style={{ whiteSpace: "nowrap" }}>{formatActorDisplay(log.operator, log.role)}</td>
                          <td style={{ whiteSpace: "nowrap" }}>{formatRoleName(log.targetRole)}</td>
                          <td>{formatPolicySummary(log.summary)}</td>
                          <td>
                            {log.diff && log.diff.length > 0 ? (
                              <ul className="perm-diff-list">
                                {log.diff.map((d, idx) => (
                                  <li key={`${log.id}-${d.field}-${idx}`} className="perm-diff-item">
                                    <strong>{formatFieldLabel(d.field)}：</strong>
                                    <span className="perm-diff-before">
                                      {formatDiffValue(d.before, d.field, toolNameMap)}
                                    </span>
                                    <span style={{ margin: "0 4px", color: "var(--text-muted)" }}>→</span>
                                    <span className="perm-diff-after">
                                      {formatDiffValue(d.after, d.field, toolNameMap)}
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>无字段差异</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        </>
      )}

      {/* 3. 普通员工只读视图（及管理员预览本人视图） */}
      {primaryTab === "policy" && !showAdminManageView && myPerms && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2>我的有效 Agent 能力与限制（只读）</h2>
              <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
                以下为系统按当前登录身份实时计算的最终有效能力；如需调整权限请联系系统管理员。
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <span className="badge ok">可用 {myPerms.summary.permittedToolsCount} 项</span>
              <span className="badge">共 {myPerms.summary.totalCatalogTools} 项候选工具</span>
            </div>
          </div>

          <div className="panel-body" style={{ display: "grid", gap: 14 }}>
            <div className="perm-filter-bar">
              <div className="perm-filter-group">
                <span className="perm-filter-label">状态：</span>
                {(
                  [
                    { id: "ALL", label: "全部" },
                    { id: "ALLOWED", label: "仅看可用" },
                    { id: "DENIED", label: "仅看受限" },
                  ] as const
                ).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`canvas-tab-pill ${statusFilter === item.id ? "active" : ""}`}
                    onClick={() => setStatusFilter(item.id)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>

              <div className="perm-filter-group">
                <span className="perm-filter-label">批次：</span>
                {(["ALL", "A", "B", "C", "D"] as const).map((b) => (
                  <button
                    key={b}
                    type="button"
                    className={`canvas-tab-pill ${batchFilter === b ? "active" : ""}`}
                    onClick={() => setBatchFilter(b)}
                  >
                    {b === "ALL" ? "全部" : `${b} 批`}
                  </button>
                ))}
              </div>

              <div className="perm-filter-group">
                <span className="perm-filter-label">风险：</span>
                {(["ALL", "L0", "L1", "L2", "L3"] as const).map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    className={`canvas-tab-pill ${riskFilter === lvl ? "active" : ""}`}
                    onClick={() => setRiskFilter(lvl)}
                  >
                    {lvl === "ALL" ? "全部" : lvl}
                  </button>
                ))}
              </div>

              <input
                className="inline-input"
                style={{ maxWidth: 220, marginLeft: "auto" }}
                placeholder="搜索动作名称、用途或原因..."
                value={searchKeyword}
                onChange={(e) => setSearchKeyword(e.target.value)}
              />
            </div>

            <div className="table-scroll">
              <table className="data-table perm-table">
                <thead>
                  <tr>
                    <th style={{ minWidth: 160 }}>动作名称与标识</th>
                    <th style={{ minWidth: 150 }}>风险等级与批次</th>
                    <th style={{ minWidth: 220 }}>用途与数据源</th>
                    <th style={{ minWidth: 140 }}>本人最终有效结果</th>
                    <th style={{ minWidth: 210 }}>字段与范围限制</th>
                    <th style={{ minWidth: 185 }}>限制原因说明</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredMyTools.map((tool) => (
                    <tr key={tool.toolId} className={!tool.effectiveAllowed ? "perm-disabled-row" : undefined}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{tool.zhName}</div>
                        <div className="perm-tool-id">{tool.toolId}</div>
                      </td>
                      <td>
                        <div style={{ display: "flex", flexDirection: "column", gap: 5, alignItems: "flex-start" }}>
                          <span className={`risk-badge ${riskClass(tool.riskLevel)}`}>
                            {formatRiskLevel(tool.riskLevel)}
                          </span>
                          <span className="meta-tag">{formatBatchLabel(tool.batch)}</span>
                          <span className={`meta-tag ${tool.enabledInBatch ? "ok" : ""}`}>
                            {tool.enabledInBatch ? "本批已启用" : "待后续批次开启"}
                          </span>
                        </div>
                      </td>
                      <td>
                        <div style={{ lineHeight: 1.5 }}>{tool.description}</div>
                        <div className="sub-en" style={{ marginTop: 3 }}>
                          数据源：{tool.dataSource || "受控 ERP 业务接口"}
                        </div>
                      </td>
                      <td>
                        <div style={{ display: "flex", flexDirection: "column", gap: 5, alignItems: "flex-start" }}>
                          <span className={`badge ${tool.effectiveAllowed ? "ok" : "danger"}`}>
                            {tool.effectiveAllowed ? "允许使用" : "当前不可用"}
                          </span>
                          {tool.effectiveAllowed && tool.requireExtraConfirm && (
                            <span className="meta-tag warn">调用需额外人工确认</span>
                          )}
                          {!tool.effectiveAllowed && (
                            <span className="sub-en">
                              ERP：{tool.erpAllowed ? "有权" : "无权"} · 策略：{tool.adminAllowed ? "放行" : "禁用"}
                            </span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="tag-strip" style={{ marginTop: 0 }}>
                          {tool.allowedFields && tool.allowedFields.length > 0 && (
                            <span className="meta-tag ok">
                              可读字段：{tool.allowedFields.slice(0, 4).map(formatFieldLabel).join("、")}
                              {tool.allowedFields.length > 4 ? ` 等 ${tool.allowedFields.length} 项` : ""}
                            </span>
                          )}
                          {tool.maskedFields && tool.maskedFields.length > 0 && (
                            <span className="meta-tag warn">
                              已屏蔽：{tool.maskedFields.map(formatFieldLabel).join("、")}
                            </span>
                          )}
                          {tool.dataScopeNote && <span className="meta-tag brand">{tool.dataScopeNote}</span>}
                          <span className={`meta-tag ${tool.canExport ? "ok" : ""}`}>
                            {tool.canExport ? "可导出" : "禁止导出"}
                          </span>
                          <span className={`meta-tag ${tool.allowSanitizedLlm ? "ok" : "warn"}`}>
                            {tool.allowSanitizedLlm ? "可传脱敏内容" : "禁传外部模型"}
                          </span>
                        </div>
                      </td>
                      <td>
                        {tool.effectiveAllowed ? (
                          <span style={{ fontSize: 12.5, color: "var(--ok)" }}>
                            已通过四维交集校验，按当前任务授权使用
                          </span>
                        ) : (
                          <span style={{ fontSize: 12.5, color: "var(--danger)", lineHeight: 1.5 }}>
                            {tool.denialReason ||
                              (!tool.erpAllowed
                                ? "ERP 岗位无权执行该动作"
                                : !tool.adminAllowed
                                  ? "管理员已在策略中禁用该工具"
                                  : !tool.enabledInBatch
                                    ? "该工具所属批次尚未开启"
                                    : "当前无执行权限")}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                  {filteredMyTools.length === 0 && (
                    <tr>
                      <td colSpan={6} style={{ textAlign: "center", color: "var(--text-muted)", padding: 24 }}>
                        当前筛选条件下无匹配工具。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}

      {/* 4. L4 受控业务操作红线卡片（管理员与普通员工均可见） */}
      <section className="panel perm-l4-panel">
        <div className="panel-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <span className="risk-badge l4">L4 · 受控业务红线</span>
            <h2>以下高风险业务操作永不向模型注册执行工具</h2>
          </div>
          <span className="badge danger">仅限原 ERP 业务入口人工办理</span>
        </div>
        <div className="panel-body">
          <p style={{ marginTop: 0, marginBottom: 14, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.6 }}>
            审批、正式提交、收发货过账、付款、删除、对外发送与权限变更均属于系统红线：无论任何岗位或配置，都不会注册为大模型可调用工具，也不能通过快捷指令、工作流模板或受控浏览器绕过。对话中涉及此类事项时，助手仅可定位原 ERP 页面并说明待办。
          </p>
          <div className="perm-l4-grid">
            {l4Actions.map((item) => (
              <div key={item.action} className="perm-l4-card">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <strong>{item.zhName}</strong>
                  <span className="risk-badge l4">禁止自动执行</span>
                </div>
                <div style={{ fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.5 }}>{item.note}</div>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
};
