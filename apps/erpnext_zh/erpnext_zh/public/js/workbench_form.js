/* U1 field vocabulary & V22-REQ-05 approval return workflow hooks. Values and IDs are untouched. */
$(document).ready(() => {
  const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const esc = value => (frappe.utils?.escape_html ? frappe.utils.escape_html(String(value ?? "")) : String(value ?? ""));
  const trade = ["Quotation", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Sales Order", "Delivery Note", "Sales Invoice"];
  const approvalDoctypes = [
    "Purchase Order", "Purchase Receipt", "Purchase Invoice",
    "Sales Order", "Delivery Note", "Sales Invoice",
    "Stock Entry", "Stock Reconciliation", "Payment Entry",
  ];
  const shared = {currency:"币种", items:"商品明细", grand_total:"含税总额", net_total:"净额", total_taxes_and_charges:"税费合计", rounded_total:"舍入后金额", rounding_adjustment:"舍入调整", workflow_state:"审批状态", terms:"条款说明", custom_return_reason:"审批退回原因"};
  const purchase = {transaction_date:"订单日期", schedule_date:"要求到货日期", set_warehouse:"默认收货仓库", status:"执行状态", per_received:"入库进度"};
  const children = {item_code:"商品编码", item_name:"商品名称", description:"商品说明", qty:"数量", uom:"计量单位", stock_uom:"库存单位", conversion_factor:"单位换算", rate:"成交单价", amount:"成交金额",
    brand:"品牌", warehouse:"仓库", price_list_rate:"价目表单价", discount_percentage:"折扣率",
    discount_amount:"折扣额（每单位）", net_rate:"折后不含税单价", net_amount:"折后不含税金额"};
  function labels(frm, mapping) {
    for (const [field, label] of Object.entries(mapping)) {
      if (frm.fields_dict[field]) frm.set_df_property(field, "label", label);
    }
  }
  function promptReturnReason(frm) {
    if (frm.selected_workflow_action !== "退回") return;
    if (frappe.dom && typeof frappe.dom.unfreeze === "function") {
      frappe.dom.unfreeze();
    }
    const clearSelectedAction = () => {
      frm.selected_workflow_action = null;
    };
    const expectedModified = String(frm.doc?.modified || "").trim();
    if (!expectedModified) {
      clearSelectedAction();
      frappe.msgprint({
        title: T("请先刷新单据", "Please Refresh Document"),
        indicator: "orange",
        message: esc(T("未获取到当前单据版本时间，请先刷新单据后再执行退回。", "Current document timestamp is unavailable. Please refresh the document before returning it for revision.")),
      });
      return new Promise(() => {});
    }
    const dialog = new frappe.ui.Dialog({
      title: T("填写审批退回原因", "Enter Approval Return Reason"),
      fields: [
        {
          fieldname: "reason",
          label: T("退回原因", "Return Reason"),
          fieldtype: "Small Text",
          reqd: 1,
          description: T(
            "请明确说明需要修改的内容（最多 500 字），提交后将原子完成退回并记录到单据评论与退回横幅中。",
            "Describe what needs revision (max 500 characters). Submitting atomically returns the document and logs the reason in comments and the return banner."
          ),
        },
      ],
      primary_action_label: T("确认退回", "Confirm Return"),
      primary_action: async values => {
        const rawReason = values?.reason ?? (typeof dialog.get_value === "function" ? dialog.get_value("reason") : "");
        const reason = String(rawReason || "").trim();
        if (!reason) {
          frappe.msgprint({
            title: T("请填写退回原因", "Return Reason Required"),
            indicator: "orange",
            message: esc(T("审批退回原因不能为空，请填写具体修改意见后再退回。", "Return reason cannot be blank. Please enter revision notes before returning.")),
          });
          return;
        }
        if (reason.length > 500) {
          frappe.msgprint({
            title: T("退回原因过长", "Return Reason Too Long"),
            indicator: "orange",
            message: esc(T("审批退回原因不能超过 500 字，请精简后再提交。", "Return reason cannot exceed 500 characters. Please shorten it and try again.")),
          });
          return;
        }
        try {
          if (typeof dialog.disable_primary_action === "function") dialog.disable_primary_action();
          await frappe.call({
            method: "hardware_erp.enterprise_roles.return_document_for_revision",
            args: {
              doctype: frm.doctype,
              docname: frm.doc.name,
              reason,
              expected_modified: expectedModified,
            },
          });
          clearSelectedAction();
          dialog.hide();
          if (typeof frappe.show_alert === "function") {
            frappe.show_alert({
              message: esc(T("已退回修改，退回原因已记录。", "Document returned for revision and reason recorded.")),
              indicator: "green",
            });
          }
          if (typeof frm.reload_doc === "function") {
            frm.reload_doc();
          }
        } catch (err) {
          if (typeof dialog.enable_primary_action === "function") dialog.enable_primary_action();
          frappe.msgprint({
            title: T("审批退回失败", "Approval Return Failed"),
            indicator: "red",
            message: esc(err?.message || T("无法完成审批退回，单据状态未变更，请刷新后重试。", "Failed to return document for revision. Document state was not changed; please refresh and retry.")),
          });
        }
      },
      secondary_action_label: T("取消", "Cancel"),
      secondary_action: () => {
        clearSelectedAction();
        dialog.hide();
      },
    });
    if (dialog.$wrapper && typeof dialog.$wrapper.on === "function") {
      dialog.$wrapper.on("hidden.bs.modal", () => clearSelectedAction());
    }
    dialog.show();
    // Never resolve or reject: interrupts Frappe native apply_workflow without unhandled rejection.
    return new Promise(() => {});
  }
  for (const dt of [
    ...trade, "Payment Entry", "Stock Entry", "Stock Reconciliation",
    "Item", "Item Group", "Customer", "Supplier", "Warehouse", "UOM", "Item Price", "Price List",
  ]) {
    const handlers = {
      refresh(frm) {
        window.hardware_workbench?.sync_form(frm);
        if (!isEn()) {
          if (trade.includes(dt)) {
            labels(frm,shared);
            if (dt === "Purchase Order") labels(frm,purchase);
            if (dt === "Delivery Note") {
              labels(frm,{issue_credit_note:"办理销售贷项",return_against:"原销售出库单"});
              frm.set_df_property("issue_credit_note","description","用于退货账务处理，不表示已经退还资金。");
            }
            const grid = frm.fields_dict.items?.grid;
            if (grid) {
              const mapping = dt === "Purchase Order" ? {...children,schedule_date:"要求到货日期",warehouse:"收货仓库"} : children;
              for (const [field,label] of Object.entries(mapping)) {
                if (grid.docfields.some(df=>df.fieldname===field)) grid.update_docfield_property(field,"label",label);
              }
            }
          }
          if (frm.fields_dict.custom_return_reason) {
            frm.set_df_property("custom_return_reason", "label", "审批退回原因");
          }
        }
        if (!isEn() && frm.doc.docstatus === 2 && frm.doc.workflow_state === "Rejected") {
          frm.page.set_indicator("已撤销","red");
        }
        const isReturned = frm.doc.docstatus === 0 && frm.doc.workflow_state === "Returned";
        if (isReturned) {
          frm.page.set_indicator(T("已退回待修改", "Returned for Revision"), "orange");
        }
        const returnReason = isReturned ? String(frm.doc.custom_return_reason || "").trim() : "";
        if (returnReason) {
          frm.set_intro(
            `${esc(T("审批退回原因：", "Approval Return Reason: "))}${esc(returnReason)}${esc(T("（修改保存后请点击“重新提交审批”）", " (Save your edits and click Resubmit for Approval)"))}`,
            "orange"
          );
        } else if (!isEn()) {
          if (["Purchase Invoice","Sales Invoice"].includes(dt)) {
            frm.set_intro("本单用于记录采购应付或销售应收，本系统不办理税务开票。退货时请核对是否同时更新库存，避免重复出入库。","blue");
          } else if (dt === "Delivery Note" && frm.doc.is_return) {
            frm.set_intro("本单记录实物退货；销售贷项和资金退款分别办理，请核对原销售出库单。","blue");
          } else if (dt === "Payment Entry") {
            frm.set_intro("收款：客户付款或供应商退款。付款：支付供应商或退还客户。资金转账：企业内部账户划转。请核对往来单位与关联单据。","blue");
          }
        }
      }
    };
    if (approvalDoctypes.includes(dt)) {
      handlers.before_workflow_action = promptReturnReason;
    }
    frappe.ui.form.on(dt, handlers);
  }
});
