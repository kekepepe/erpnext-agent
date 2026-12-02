# 合成预览启动与停用

在候选仓库根目录操作。使用 Batch 1 已建好的隔离站点 `frontend` 及其原卷。Docker Desktop 启动后先核对项目、镜像和卷。批次证据中的端口会随容器重新启动发生变化。

```sh
export COMPOSE_DISABLE_ENV_FILE=1
export COMPOSE_PROJECT_NAME="$(jq -er .environment.compose_project phase0/evidence/erp-expansion/batch-1.json)"
export ERP_EXPANSION_IMAGE_TAG="$(printf '%s' "$COMPOSE_PROJECT_NAME" | tr _ -)"
preview_compose() {
  docker compose -p "$COMPOSE_PROJECT_NAME" \
    -f phase0/compose.yaml -f phase0/compose.zh.yaml -f phase0/compose.workbench.yaml \
    -f phase0/expansion/compose.batch-1.yaml -f phase0/expansion/compose.batch-3.yaml \
    -f phase0/expansion/compose.batch-4.yaml -f phase0/expansion/compose.batch-7.yaml \
    -f phase0/expansion/compose.batch-8.yaml -f phase0/expansion/compose.batch-9.yaml \
    -f phase0/expansion/compose.batch-15.yaml "$@"
}
preview_compose ps -a
docker volume ls --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
```

确认项目及四个卷与 Batch 1 证据一致，`create-site` 已退出且退出码为 0，后端的挂载路径来自当前候选工作区。缺少已建站点或项目属另一工作区时，由预览维护人另行安排隔离准备。

```sh
preview_compose start db redis-cache redis-queue backend frontend queue-long queue-short scheduler websocket
binding="$(preview_compose port frontend 8080)"
case "$binding" in
  127.0.0.1:8080) return 1 2>/dev/null || exit 1 ;;
  127.0.0.1:[0-9]*) ;;
  *) return 1 2>/dev/null || exit 1 ;;
esac
export PHASE0_BASE_URL="http://$binding"
export PHASE0_CHECK_PORT="${binding##*:}"
```

若发现端口变化，更新同源设置。以下命令沿用隔离后端进程内的合成签名配置，操作终端需关闭命令追踪。

```sh
set +x
export ERP_EXPANSION_REALTIME_ORIGIN="$PHASE0_BASE_URL"
export ERP_EXPANSION_COMMERCE_ORIGIN="$PHASE0_BASE_URL"
export ERP_EXPANSION_MOCK_ORDER_SECRET="$(preview_compose exec -T backend printenv ERP_EXPANSION_MOCK_ORDER_SECRET)"
test -n "$ERP_EXPANSION_MOCK_ORDER_SECRET" &&
  preview_compose up -d --no-deps --no-build --force-recreate backend
unset ERP_EXPANSION_MOCK_ORDER_SECRET
preview_compose exec -T backend bench --site frontend clear-cache
preview_compose exec -T frontend nginx -s reload
./scripts/phase0-check.sh
```

现场以 `PHASE0_BASE_URL` 为准。Batch 18 的实际地址和服务版本见[最终证据](../phase0/evidence/erp-expansion/batch-18.json)。由维护人分别分配临时合成岗位及买方账号。

| 使用者 | 入口与操作 |
| --- | --- |
| 内部岗位 | `/desk/hardware-workbench` → 经营首页、对应岗位看板或实时待办。选日期、公司和仓库后检查来源、更新时间，再从表格钻取或导出。 |
| 电商复核岗 | 工作台 → 电商管理。按渠道和外部单号定位，核对价格、收货信息和异常。人工确认后可创建或关联原生销售订单草稿。正式审批、提交和出入库在原生界面完成。 |
| 合成 B2B 买方 | `/b2b-order`。登录后按包装和起订量选商品，核对收货信息并提交申请，再查看回执和进度。 |
| W6 试点岗 | `/w6-entry`。查看有权访问的来源单据，录入采购入库或销售出库草稿。 |
| 技术验收人员 | `python3 scripts/validate-expansion-batch.py --batch 18`。需要 Python 3.11+、Node 和 Chrome；脚本自动发现当前隔离端口并执行合成回归。 |

退出使用时先登出。保留数据并停止整个预览可执行 `preview_compose stop`。该命令保留容器和四个卷，恢复时重复上面的启动和健康检查。

如需保持 ERP 访问并关闭扩展，为相同 Compose 文件链追加一个本地覆盖文件。对 `backend`、`queue-long`、`queue-short` 设置环境变量 `ERP_EXPANSION_WORKBENCH_HOME=0`、`ERP_EXPANSION_COMMERCE=0`、`ERP_EXPANSION_REALTIME=0`、`ERP_EXPANSION_REPORTS_DATA=""`、`ERP_EXPANSION_REPORTS_COMPANY=""`、`ERP_EXPANSION_REPORTS_WAREHOUSES="[]"`。每次重建后端前按启动步骤读取原进程的合成签名配置，重建后清除终端变量。

把覆盖文件作为最后一个 `-f` 参数，执行 `up -d --no-deps --no-build --force-recreate backend queue-long queue-short`。再清站点缓存、重载 Nginx，验证原生工作台、W6、库存报表及扩展拒绝。Batch 17 在独立恢复站验证了后端切回。重新启用时移除本地覆盖，重建同三项服务后复验。恢复原件由维护人受控保管。
