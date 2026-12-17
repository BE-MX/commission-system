<template>
  <div class="invoice-page">
    <InvoiceMobilePage v-if="isMobile" :page="listPage" :editor="editor" :shipment-capabilities="shipmentCapabilities"
      :can-paste-import="canPasteImport" :paste-import-disabled-reason="pasteImportDisabledReason" :linked-task-active="linkedTaskActive"
      @detail="row => invoiceDetailRef.open(row)" @copy="copyInvoiceNo" @stock-monthly="stockMonthlyVisible = true"
      @paste="pasteImportVisible = true" @whole-paste="wholeOrderPasteVisible = true"
      @shipment="shipmentInvoice = $event" @waybill="waybillInvoice = $event" @declaration="openDeclaration($event)" @reconcile="customerReconcileId = $event" @lifecycle="openLifecycle" />
    <template v-else>
    <!-- 金色极光背景（纯装饰；与工作台同源 styles/liquid-glass.css） -->
    <div class="invoice-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <div class="page-header">
      <div>
        <h2>订单发票管理</h2>
      </div>
    </div>

    <el-alert v-if="!shipmentCapabilities.enabled" :title="shipmentCapabilities.reason || '预售出库暂未启用'" type="info" :closable="false" />
    <InvoiceOverview
      v-model:date-range="summaryDateRange"
      :summary="summary"
      :loading="summaryLoading"
      :error="summaryError"
      :money="money"
      :active-metric="summaryMetric"
      @range-change="handleDateRangeChange"
      @toggle-metric="toggleSummaryMetric"
      @open-stock-monthly="stockMonthlyVisible = true"
    />

    <section ref="panelRef" class="table-card invoice-panel">
      <FilterBar label="发票筛选" :loading="loading" :pending="hasPendingSearch" @search="handleSearch" @reset="resetFilters">
        <el-input
          v-model="filters.keyword"
          clearable
          placeholder="搜索发票号/客户"
          class="filter-w-lg"
          aria-label="搜索发票"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-input v-model="filters.order_id" clearable placeholder="订单 ID" aria-label="订单 ID" class="filter-w-md" />
        <el-select v-model="filters.order_type" clearable placeholder="订单类型" aria-label="订单类型" class="filter-w-sm">
          <el-option label="库存单" value="stock" />
          <el-option label="生产单" value="production" />
          <el-option label="预售单" value="presale" />
        </el-select>
        <el-select v-model="filters.status" clearable placeholder="状态" aria-label="发票状态" class="filter-w-sm">
          <el-option v-for="option in statusOptions" :key="option.value" :label="option.label" :value="option.value" />
        </el-select>
        <el-tag v-if="summaryMetric" closable @close="toggleSummaryMetric(summaryMetric)">
          {{ summaryMetric === 'new_sign' ? '新签订单' : '首返订单' }}
        </el-tag>
      </FilterBar>

      <!-- 操作行：主操作按钮组 + TableTools 四图标（Action Bar Spec） -->
      <div class="action-bar">
        <GlassButton v-permission="'invoice:write'" variant="primary" :left-icon="Box" @click="openCreate('stock')">新建库存单</GlassButton>
        <GlassButton v-permission="'invoice:write'" variant="secondary" :left-icon="Tools" @click="openCreate('production')">新建生产单</GlassButton>
        <GlassButton v-permission="'invoice:write'" variant="secondary" :left-icon="Calendar" :disabled="!shipmentCapabilities.enabled" @click="openCreate('presale')">新建预售单</GlassButton>
        <!-- 旧版下单入口（过渡期）：新版为默认，旧版布局给习惯老流程的同事 -->
        <el-dropdown v-permission="'invoice:write'" trigger="click" @command="openLegacyCreate">
          <GlassButton variant="secondary">
            旧版入口<el-icon><ArrowDown /></el-icon>
          </GlassButton>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="stock">库存单（旧版）</el-dropdown-item>
              <el-dropdown-item command="production">生产单（旧版）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <TableTools
          v-model:visible-keys="visibleKeys"
          v-model:density="density"
          :columns="columnDefs"
          :fullscreen="isFullscreen"
          :loading="loading"
          @refresh="loadInvoices"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus v-if="hasData && listErrorMessage" :error="listErrorMessage" :has-data="hasData" :data-page="dataPage" @retry="loadInvoices" />
      <el-table
        ref="invoiceTable"
        v-loading="loading"
        v-sticky-scrollbar
        :data="invoices"
        border
        class="list-table invoice-table"
        :class="densityClass"
        :max-height="isFullscreen ? undefined : 640"
        @sort-change="handleTableSort"
      >
        <template #empty>
          <ListPageStatus :error="listErrorMessage" :loading="loading || (!hasLoaded && !listErrorMessage)" @retry="loadInvoices">
            <el-empty :image-size="96" :description="hasActiveFilters ? '没有符合条件的发票' : '暂无发票，新建一张发票后会显示在这里'">
              <GlassButton v-if="hasActiveFilters" :left-icon="RefreshLeft" @click="resetFilters">重置筛选</GlassButton>
            </el-empty>
          </ListPageStatus>
        </template>
        <el-table-column
          v-for="column in visibleColumns"
          :key="column.key"
          :prop="column.prop || (column.key === 'created_by' ? 'created_by_name' : column.key)" :sortable="column.sortable === false ? false : 'custom'"
          :label="column.label"
          :min-width="column.fitContent ? columnWidths[column.key] ?? column.minWidth : column.minWidth"
          :max-width="column.maxWidth"
          :fixed="column.fixed"
          :align="column.align"
          :class-name="[column.className, column.fitContent && `invoice-col-${column.key}`].filter(Boolean).join(' ')"
          :show-overflow-tooltip="Boolean(column.tooltip)"
        >
          <template #header>
            <span :title="column.sortable === false ? column.label : `按${column.sortLabel || column.label}排序`">{{ column.label }}</span>
          </template>
          <template #default="{ row }">
            <div v-if="column.key === 'invoice_no'" class="invoice-pair">
              <div class="invoice-number-line">
                <button type="button" class="invoice-number invoice-number-button" @click="invoiceDetailRef.open(row)">{{ row.invoice_no }}</button>
                <button type="button" class="invoice-copy-button" :aria-label="`复制发票号 ${row.invoice_no}`" :aria-disabled="copyingInvoiceNos.has(row.invoice_no)" title="复制发票号" @click.stop="copyInvoiceNo(row.invoice_no)"><el-icon :class="{ 'is-copying': copyingInvoiceNos.has(row.invoice_no) }"><CopyDocument /></el-icon></button>
              </div>
              <div class="invoice-meta-line"><StatusBadge size="small" :type="orderTypeTone(row.order_type)" effect="plain">{{ orderTypeLabel(row.order_type) }}</StatusBadge><span class="invoice-secondary">（{{ row.invoice_date }}）</span></div>
              <InvoiceAnomalyBadge :anomalies="row.anomalies || []" />
            </div>
            <span v-else-if="column.key === 'customer_name'" class="invoice-customer-name">{{ row.customer_name }}</span>
            <span v-else-if="column.key === 'item_count'" class="invoice-model-quantity" :title="`型号：${row.item_count ?? '—'} 行（含配件）；数量：${row.total_quantity ?? '—'}`">{{ row.item_count ?? '—' }} / {{ row.total_quantity ?? '—' }}</span>
            <template v-else-if="column.key === 'order_amount' || column.key === 'total_amount'">
              <span class="invoice-money"><span v-if="row.currency && row.currency.toUpperCase() !== 'USD'">{{ row.currency }} </span>{{ money(row[column.key]) }}</span>
            </template>
            <template v-else-if="column.key === 'received_amount'">
              <span class="invoice-money invoice-received" :title="row.received_amount == null ? '暂无可显示的已确认回款金额' : undefined" :class="`invoice-received--${receivedAmountTone(row.received_amount, row.receipt_payable_amount ?? row.total_amount)}`"><span v-if="row.received_amount != null && row.currency && row.currency.toUpperCase() !== 'USD'">{{ row.currency }} </span>{{ row.received_amount == null ? '—' : money(row.received_amount) }}</span>
            </template>
            <div v-else-if="column.key === 'status'" class="invoice-pair invoice-statuses">
              <div class="invoice-status-main">
                <StatusBadge size="small" :type="statusType(row.status)" effect="plain">{{ invoiceIsLocal(row) ? businessLabel(row.commerce_status) : statusText(row.status) }}</StatusBadge>
              </div>
              <span class="invoice-secondary invoice-sync-text" :class="`invoice-sync-text--${syncType(row.sync_status)}`">小满：<InvoiceSyncTaskStatus v-if="!invoiceIsLocal(row) && row.sync_task" :invoice-id="row.id" :task="row.sync_task" compact @updated="row.sync_task = $event" @finished="refreshUpdate" /><template v-else>{{ invoiceIsLocal(row) ? '无需小满同步' : syncText(row.sync_status) }}</template></span>
            </div>
            <template v-else-if="column.key === 'created_by'">{{ row.created_by_name || '-' }}</template>
            <template v-else-if="column.key === 'created_at'">{{ formatDateTime(row.created_at) }}</template>
            <template v-else>{{ row[column.prop] }}</template>
          </template>
        </el-table-column>
        <el-table-column class-name="table-action-column" label="操作" min-width="220" max-width="260" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button v-if="!row.delegate_read_only" v-permission="'invoice:write'" link type="primary" :disabled="isInvoiceDeleting(row.id) || ['cancel_pending','cancelled'].includes(row.status) || (invoiceIsLocal(row) && row.commerce_status !== 'draft')" @click="openEdit(row.id)">
                <el-icon><Edit /></el-icon>
                编辑
              </el-button>
              <GlassButton v-if="!row.delegate_read_only && !row.delegate_portal_followup && invoiceIsLocal(row)" v-permission="'invoice:read'" variant="link" left-icon="Box" @click="router.push({ path: '/invoice/native', query: { invoice: String(row.id) } })">履约</GlassButton>
              <el-button
                v-permission="'invoice:sync'"
                v-if="!row.delegate_read_only && !invoiceIsLocal(row)"
                link
                type="warning"
                :loading="isInvoiceSyncing(row.id)"
                :disabled="isInvoiceDeleting(row.id) || ['cancel_pending','cancelled'].includes(row.status) || invoiceSyncTaskBlocked(row.sync_task)"
                @click="validateAndSync(row.id)"
              >
                <el-icon><Refresh /></el-icon>
                {{ row.sync_task?.status === 'failed' ? '重新同步' : invoiceSyncTaskText(row.sync_task) || (isInvoiceSyncing(row.id) ? '同步中' : '同步') }}
              </el-button>
              <el-dropdown
                v-if="!row.delegate_read_only && !row.delegate_portal_followup && !invoiceIsLocal(row) && row.sync_status === 'sync_uncertain'"
                v-permission="'invoice:admin'"
                trigger="click"
                @command="command => resolveUncertain(row, command)"
              >
                <el-button link type="danger"><el-icon><Check /></el-icon>处理待核对</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item v-if="!row.xiaoman_order_id" command="bind_order">绑定已生成订单</el-dropdown-item>
                    <el-dropdown-item v-if="!row.xiaoman_order_id" command="confirm_not_created">确认未生成并允许重试</el-dropdown-item>
                    <el-dropdown-item v-if="row.xiaoman_order_id" command="confirm_existing">核实原订单更新结果</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-button v-if="!row.delegate_read_only && !row.delegate_portal_followup && row.order_type === 'presale' && !invoiceIsLocal(row)" v-permission="'shipment:write'" link type="primary" :disabled="!shipmentCapabilities.enabled || row.sync_status !== 'synced' || ['cancel_pending','cancelled'].includes(row.status)" @click="shipmentInvoice = row"><el-icon><Box /></el-icon>生成出库单</el-button>
              <el-dropdown trigger="click" placement="bottom-end">
                <el-button link>更多<el-icon><ArrowDown /></el-icon></el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <div v-if="hasWaybillEntry(row)" v-permission="'invoice:write'" role="none">
                      <div v-permission="'invoice_shipping:write'" role="none">
                        <el-dropdown-item :disabled="isInvoiceDeleting(row.id)" @click="waybillInvoice = row">物流面单</el-dropdown-item>
                      </div>
                      <div v-permission="'invoice_declaration:write'" role="none">
                        <el-dropdown-item :disabled="isInvoiceDeleting(row.id)" @click="openDeclaration(row)">申报单</el-dropdown-item>
                      </div>
                    </div>
                    <div v-if="!row.delegate_read_only && !row.delegate_portal_followup && !invoiceIsLocal(row) && row.order_type === 'stock' && row.xiaoman_order_id && ['manual', 'okki_screenshot', 'external_api'].includes(row.source_type)" v-permission="'invoice:write'" role="none">
                      <div v-permission="'receipt:admin'" role="none"><div v-permission="'shipping_inspection:admin'" role="none">
                        <el-dropdown-item :disabled="isInvoiceSyncing(row.id) || isInvoiceDeleting(row.id)" @click="customerReconcileId = row.id">从小满同步客户</el-dropdown-item>
                      </div></div>
                    </div>
                    <el-dropdown-item v-if="!row.delegate_read_only && !row.delegate_portal_followup && invoiceIsLocal(row)" @click="router.push({ path: '/invoice/native', query: { invoice: String(row.id) } })">订单履约与资金</el-dropdown-item>
                    <el-dropdown-item :icon="Download" @click="handleExport('excel', row)">导出 Excel</el-dropdown-item>
                    <el-dropdown-item :icon="Download" @click="handleExport('pdf', row)">导出 PDF</el-dropdown-item>
                    <el-dropdown-item :icon="Download" @click="handleExport('print', row)">打印 / 预览</el-dropdown-item>
                    <div v-permission="'invoice:read'" role="none">
                      <el-dropdown-item :icon="Document" @click="openSyncLogs(row)">日志</el-dropdown-item>
                    </div>
                    <div v-if="!row.delegate_read_only && !row.delegate_portal_followup && !invoiceIsLocal(row)" v-permission="'invoice:admin'" role="none">
                      <el-dropdown-item :disabled="isInvoiceDeleting(row.id)" @click="openLifecycle(row)">取消 / 恢复</el-dropdown-item>
                    </div>
                    <div v-if="!row.delegate_read_only && !row.delegate_portal_followup && !invoiceIsLocal(row)" v-permission="'invoice:delete'" role="none">
                      <el-dropdown-item v-if="usesRelatedInvoiceDeletion(row) && row.status !== 'cancelled'" divided class="invoice-danger-action" :aria-busy="isInvoiceDeleting(row.id)" :disabled="isInvoiceDeleting(row.id) || isInvoiceSyncing(row.id)" @click="removeInvoice(row)">
                        <el-icon><Delete /></el-icon>
                        {{ isInvoiceDeleting(row.id) ? '处理中' : row.status === 'cancel_pending' ? '继续删除' : '删除' }}
                      </el-dropdown-item>
                      <el-dropdown-item v-if="!usesRelatedInvoiceDeletion(row) && !['cancel_pending','cancelled'].includes(row.status)" divided class="invoice-danger-action" :aria-busy="isInvoiceDeleting(row.id)" :disabled="isInvoiceDeleting(row.id) || isInvoiceSyncing(row.id)" @click="removeInvoice(row)">
                        <el-icon><Delete /></el-icon>
                        删除
                      </el-dropdown-item>
                    </div>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>

            </div>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100]"
        layout="total, sizes, prev, pager, next"
        class="pager"
        @size-change="handleSizeChange"
        @current-change="handlePageChange"
      />
    </section>

    <el-drawer v-model="drawerVisible" :title="drawerTitle" size="94%"
               :before-close="beforeEditorClose" body-class="invoice-modern-drawer-body" footer-class="invoice-modern-drawer-footer">
      <template #default>
        <el-form label-position="top" ref="formRef" :model="form" :disabled="editor.editorBusy.value || invoiceSyncTaskBlocked(form.sync_task)" class="invoice-form">
          <div :class="['drawer-panes', sideCollapsed ? 'is-side-collapsed' : '']">
            <!-- 左窗格：录入主流（客户/订单 → 产品明细 → 配件明细），独立滚动 -->
            <main class="pane pane-main">
              <InvoiceRouteField v-if="!form.delegate_portal_followup" :form="form" :dirty="editor.hasUnsavedChanges.value" @changed="openEdit(form.id)" @default-applied="editor.acceptAutomaticDefault" />
              <InvoiceSyncTaskStatus v-if="!invoiceIsLocal(form) && form.sync_task" :invoice-id="form.id" :task="form.sync_task" :active="drawerVisible" @updated="form.sync_task = $event" @finished="editor.refreshSyncTask" />
              <LinkedSyncResult v-if="!invoiceIsLocal(form)"
                :operation="linkedOperation"
                :followup-only="form.delegate_portal_followup"
                :busy="linkedBusy"
                :refreshing="linkedLoading"
                :active="drawerVisible"
                @refresh="refreshLinked"
                @retry="retryLinked"
                @recheck="recheckLinked"
                @close="closeLinked"
                @resolve="resolveLinked"
              />
              <InvoiceOrderCustomerFields
                v-model:contact-details-expanded="editor.contactDetailsExpanded.value"
                :contact-details-complete="editor.contactDetailsComplete.value"
                v-model:selected-customer="selectedCustomer" :active="drawerVisible"
                v-model:private-only-company="privateOnlyCompany"
                :form="form" :validation-errors="editor.validationErrors"
                :sales-user-options="salesUserOptions" :customer-options="customerOptions"
                :customer-loading="customerLoading"
                :customer-has-more="customerHasMore" :okki-bound="okkiBound"
                :can-toggle-private="canTogglePrivate" :customer-rule="customerRule"
                :last-order-date="lastOrderDate" :invoice-no-taken="invoiceNoTaken"
                :previous-invoice-no="previousInvoiceNo" :on-sales-user-change="onSalesUserChange"
                :search-customers="searchCustomers" :on-customer-change="onCustomerChange"
                :load-more-customers="loadMoreCustomers" :select-synced-customer="selectSyncedCustomer"
                :mark-customer-grade-touched="markCustomerGradeTouched"
                :on-invoice-no-input="onInvoiceNoInput" :on-invoice-no-blur="onInvoiceNoBlur"
                :on-currency-change="onCurrencyChange" :mark-okki-flag-touched="markOkkiFlagTouched"
                @open-whole-order-paste="wholeOrderPasteVisible = true"
              />

              <LocalInvoiceLines v-if="invoiceIsLocal(form)" :form="form" />
              <InvoiceHairTable v-else
                class="form-card"
                :invoice-id="form.id"
                :active="drawerVisible"
                :items="hairItems"
                :item-groups="form.item_groups"
                :group-counts="groupCounts"
                :presale-history="form.presale_history"
                v-model:active-group-key="activeGroupKey"
                :quantity-error-row="quantityErrorRow"
                :is-production="isProduction"
                :entry-options="entryOptions"
                :can-paste-import="canPasteImport"
                :paste-import-disabled-reason="pasteImportDisabledReason"
                :load-line-options="loadLineOptions"
                :on-line-filter-change="onLineFilterChange"
                :on-custom-field-change="onCustomFieldChange"
                :on-price-input="onPriceInput"
                :on-line-discount-change="onLineDiscountChange"
                :update-line-total="updateLineTotal"
                :money="money"
                @paste="pasteImportVisible = true"
                @copy="copyLine"
                @add-blank="addBlankLine"
                @remove="removeLine"
                @remove-many="removeLines"
                @create-group="createItemGroup"
                @rename-group="renameItemGroup"
                @delete-group="deleteItemGroup"
                @move-many="moveRowsToGroup($event.rows, $event.targetKey)"
              />

              <InvoiceAccessoryTable v-if="!invoiceIsLocal(form)"
                class="form-card"
                :items="accessoryItems"
                :quantity-error-row="quantityErrorRow"
                :options="accessoryOptions"
                :loading="accessoryLoading"
                :search-options="searchAccessoryOptions"
                :money="money"
                @add="addAccessory"
                @select="selectAccessory"
                @change="updateAccessoryTotal"
                @remove="removeAccessory"
                @remove-many="removeAccessories"
              />

              <!-- 卡片 4：物流与备注（快递渠道 → 运费/包装 → 指定跟单员 → 备注） -->
              <section class="form-card">
                <div class="card-title"><span class="step">4</span>物流与备注</div>
                <el-form-item label="快递渠道" required data-invoice-field="express_channel" :error="editor.validationErrors.express_channel">
                  <InvoiceExpressChannelPicker v-model="form.express_channel" :payment-method="form.internal_payment_method"
                    :notice="editor.expressChannelNotice.value" />
                </el-form-item>
                <div class="fgrid logistics-fees-row">
                  <el-form-item label="运费">
                    <el-input-number v-model="form.shipping_fee" :disabled="form.order_type === 'presale'"
                                     :min="0" :precision="2" controls-position="right" />
                  </el-form-item>
                  <el-form-item label="包装数量">
                    <el-input-number v-model="form.packaging_quantity" :min="0" :precision="0" controls-position="right" />
                  </el-form-item>
                  <el-form-item label="包装费用">
                    <el-input-number v-model="form.internal_accessory" :min="0" :precision="2" controls-position="right" />
                  </el-form-item>
                </div>
                <el-form-item label="指定跟单员">
                  <el-select
                    v-model="form.merchandiser_id"
                    clearable
                    filterable
                    placeholder="选择具有「跟单员」角色的用户"
                    style="width: 320px"
                  >
                    <el-option
                      v-for="user in merchandiserOptions"
                      :key="user.id"
                      :label="`${user.real_name}（${user.username}）`"
                      :value="user.id"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="备注" class="remark-gold-item">
                  <el-input
                    v-model="form.remark"
                    type="textarea"
                    class="remark-gold"
                    :autosize="{ minRows: 2, maxRows: 4 }"
                    maxlength="500"
                  />
                  <div class="field-tip">备注内容将自动带入到出库单中</div>
                </el-form-item>
              </section>
            </main>

            <!-- 右窗格：金额/结算/回款，独立滚动 -->
            <!-- 右窗格可收起：明细列多时让表格吃满宽度；页脚始终显示订单总额，收起不会丢金额 -->
            <el-tooltip :content="sideCollapsed ? '展开结算栏' : '收起结算栏'" placement="left">
              <button type="button" class="side-toggle" :aria-expanded="!sideCollapsed"
                      :aria-label="sideCollapsed ? '展开结算栏' : '收起结算栏'" @click="toggleSidePane">
                <el-icon><component :is="sideCollapsed ? DArrowLeft : DArrowRight" /></el-icon>
              </button>
            </el-tooltip>

            <aside class="pane pane-side">
              <InvoiceSummaryCard
                class="form-card"
                :form="form"
                :total="formTotal"
                :base-amount="formBaseAmount"
                :hair-amount="formHairPrice"
                :hair-discount="formLineDiscountTotal"
                :accessory-amount="formAccessoryAmount"
                :accessory-discount="formAccessoryDiscount"
                :money="money"
              />

              <InvoiceSettlementFields
                :validation-errors="editor.validationErrors"
                class="form-card"
                :form="form"
                :total="formTotal"
                :settlement-error="settlementError"
                :total-discount="formHairDiscountAbs"
                :money="money"
                :on-payment-method-change="onPaymentMethodChange"
                :on-handling-fee-input="markHandlingFeeTouched"
                :on-recalculate-handling-fee="editor.recalculateHandlingFee"
                :on-total-discount-change="applyTotalDiscount"
              />

              <InvoiceReceiptFields v-if="drawerVisible && !invoiceIsLocal(form) && !form.delegate_portal_followup" class="form-card" :form="form" :total="formTotal" :locked="editor.receiptLocked.value" @sync="saveAndSync" />
            </aside>
          </div>
        </el-form>
      </template>

      <template #footer>
        <InvoiceTotalsFooter
          :form="form"
          :total="formTotal"
          :base-amount="formBaseAmount"
          :money="money"
          :syncing="saveAndSyncSubmitting"
          :sync-blocked="linkedTaskActive"
          sync-blocked-reason="请先在上方处理未结束的关联同步任务"
          @cancel="closeEditor"
          @save="saveDraft"
          @sync="saveAndSync"
        />
      </template>
    </el-drawer>

    </template>

    <StockMonthlyDrawer v-model="stockMonthlyVisible" @open-invoice="id => invoiceDetailRef.open({ id })" />
    <InvoicePasteImport
      v-model="pasteImportVisible"
      :customer-id="form.customer_id"
      :customer-name="form.customer_name"
      :order-type="form.order_type"
      :currency="form.currency"
      :target-group-name="activeGroupName"
      :existing-items="form.items"
      @append="appendPastedLines"
    />

    <ShipmentSettlementDialog v-if="shipmentInvoice" :invoice="shipmentInvoice" @close="shipmentInvoice = null" @saved="refreshUpdate" />
    <InvoiceWaybillDialog ref="waybillDialog" v-if="waybillInvoice" :key="waybillInvoice.id" :invoice="waybillInvoice" @close="waybillInvoice = null"
      @declaration="openDeclaration(waybillInvoice, $event)"
      @auto-declaration="openDeclaration(waybillInvoice, $event.shipment_id, $event)" />
    <InvoiceDeclarationDialog v-if="declaration" :key="declaration.invoice.id" v-bind="declaration"
      @declaration-updated="waybillDialog?.clearDeclaration($event)"
      @close="declaration = null" @waybill="waybillInvoice = declaration.invoice; declaration = null" />
    <InvoiceScreenshotImport
      :presale-enabled="shipmentCapabilities.enabled"
      v-model="screenshotImportVisible"
      @apply="applyScreenshotPreview"
    />

    <InvoiceWholeOrderPaste
      v-model="wholeOrderPasteVisible"
      :match-customer="matchWholeOrderCustomer"
      :customer-id="form.customer_id"
      :order-type="form.order_type"
      :currency="form.currency"
      @apply="applyWholeOrderPaste"
    />

    <!-- 旧版下单抽屉（过渡期）：与新版共享编辑器状态和整单粘贴对话框，
         产品明细的「从 Excel 粘贴」入口也在两版中共用。 -->
    <InvoiceLegacyDrawer
      :editor="editor"
      :money="money"
      @open-paste="wholeOrderPasteVisible = true"
      @open-legacy-paste="pasteImportVisible = true"
    />

    <InvoiceSyncCompletion :message="syncCompletionMessage" @dismiss="syncCompletionMessage = ''" />

    <InvoiceLifecycle v-if="lifecycleInvoiceId !== null" :key="lifecycleInvoiceId" ref="lifecycleRef" :invoice-id="lifecycleInvoiceId" @changed="refreshUpdate" />

    <InvoiceDetailDialog :mobile="isMobile" @edit="id => !isInvoiceDeleting(id) && openEdit(id)" ref="invoiceDetailRef" @print="row => handleExport('print', row)" />
    <InvoiceCustomerReconcileDialog v-if="customerReconcileId" :invoice-id="customerReconcileId" @close="customerReconcileId = null" @saved="refreshUpdate" />
    <InvoiceSyncLogsDialog
      v-model="syncLogsVisible"
      :title="syncLogsTitle"
      :loading="syncLogsLoading"
      :rows="syncLogs"
      :format-date-time="formatDateTime"
      :action-text="actionText"
    />
  </div>
</template>

<script setup>
import InvoiceMobilePage from './mobile/InvoiceMobilePage.vue'
import { useInvoiceMobile } from './composables/useInvoiceMobile'
import { onBeforeRouteLeave } from 'vue-router'
import InvoiceSyncCompletion from './components/InvoiceSyncCompletion.vue'
import InvoiceCustomerReconcileDialog from './components/InvoiceCustomerReconcileDialog.vue'
import ShipmentSettlementDialog from './components/ShipmentSettlementDialog.vue'
import InvoiceWaybillDialog from './components/InvoiceWaybillDialog.vue'
import { hasWaybillEntry } from './composables/invoiceWaybill'
import InvoiceDetailDialog from './components/InvoiceDetailDialog.vue'
import InvoiceAnomalyBadge from './components/InvoiceAnomalyBadge.vue'
import { useInvoiceShipments, orderTypeLabel } from './composables/useInvoiceShipments'
import { useInvoiceImportDialogs } from './composables/useInvoiceImportDialogs'
import InvoiceLifecycle from './components/InvoiceLifecycle.vue'
import { computed, defineAsyncComponent, nextTick, onDeactivated, onUnmounted, ref, watch } from 'vue'
import { ArrowDown, Box, Calendar, CopyDocument, DArrowLeft, DArrowRight, Delete, Document, Download, Edit, Refresh, RefreshLeft, Search, Tools } from '@element-plus/icons-vue'
import { copyText } from '@/utils/clipboard'
import { notifyFeedback } from '@/utils/feedback'
import { useInvoiceColumnWidths } from './composables/useInvoiceColumnWidths'
import { receivedAmountTone } from './invoiceListPresentation'
import { useRouter, useRoute } from 'vue-router'
import { useInvoiceEditor } from './composables/useInvoiceEditor'
import { useInvoiceManagePage } from './composables/useInvoiceManagePage'
import { provideInvoiceSyncActivity } from './composables/invoiceSyncActivity'
import InvoicePasteImport from './components/InvoicePasteImport.vue'
import InvoiceWholeOrderPaste from './components/InvoiceWholeOrderPaste.vue'
import InvoiceLegacyDrawer from './components/legacy/InvoiceLegacyDrawer.vue'
import InvoiceOrderCustomerFields from './components/InvoiceOrderCustomerFields.vue'
import InvoiceScreenshotImport from './components/InvoiceScreenshotImport.vue'
import InvoiceSyncLogsDialog from './components/InvoiceSyncLogsDialog.vue'
import InvoiceAccessoryTable from './components/InvoiceAccessoryTable.vue'
import InvoiceReceiptFields from './components/InvoiceReceiptFields.vue'
import InvoiceSettlementFields from './components/InvoiceSettlementFields.vue'
import InvoiceExpressChannelPicker from './components/InvoiceExpressChannelPicker.vue'
import InvoiceSummaryCard from './components/InvoiceSummaryCard.vue'
import InvoiceTotalsFooter from './components/InvoiceTotalsFooter.vue'
import InvoiceOverview from './components/InvoiceOverview.vue'
import StockMonthlyDrawer from './components/StockMonthlyDrawer.vue'
import LocalInvoiceLines from '@/views/commerce-transition/LocalInvoiceLines.vue'
import InvoiceRouteField from '@/views/commerce-transition/InvoiceRouteField.vue'
import { invoiceIsLocal, businessLabel } from '@/views/commerce-transition/routeState'
import LinkedSyncResult from './components/LinkedSyncResult.vue'
import InvoiceSyncTaskStatus from './components/InvoiceSyncTaskStatus.vue'
import { invoiceSyncTaskBlocked, invoiceSyncTaskText } from './composables/invoiceSyncTaskState'
import InvoiceHairTable from './components/InvoiceHairTable.vue'
import TableTools from '@/components/TableTools.vue'
import FilterBar from '@/components/FilterBar.vue'
import ListPageStatus from '@/components/ListPageStatus.vue'

const { shipmentInvoice, shipmentCapabilities } = useInvoiceShipments()
provideInvoiceSyncActivity()
const listPage = useInvoiceManagePage()
const isMobile = useInvoiceMobile()
const invoiceDetailRef = ref(null)
const customerReconcileId = ref(null)
const InvoiceDeclarationDialog = defineAsyncComponent(() => import('./components/InvoiceDeclarationDialog.vue'))
const waybillDialog = ref(null)
const { waybillInvoice, declaration } = listPage
function openDeclaration(invoice, shipmentId, autoDeclaration) {
  if (!invoice) return
  declaration.value = { invoice, shipmentId, autoDeclaration }
  if (!autoDeclaration) waybillInvoice.value = null
}
onDeactivated(() => {
  waybillInvoice.value = null
  declaration.value = null
})
const stockMonthlyVisible = ref(false)
// 结算栏收起状态按用户记忆：明细列多的人长期要宽表格，不必每次手动收
const SIDE_COLLAPSE_KEY = 'invoice-drawer-side-collapsed'
const sideCollapsed = ref(localStorage.getItem(SIDE_COLLAPSE_KEY) === '1')
function toggleSidePane() {
  sideCollapsed.value = !sideCollapsed.value
  localStorage.setItem(SIDE_COLLAPSE_KEY, sideCollapsed.value ? '1' : '0')
}
const {
  handleTableSort, actionText, bindIssueHandler, filters, formatDateTime, handleExport, invoices, loadInvoices,
  loading, money, openSyncLogs, page, pageSize, total, removeInvoice, statusText, statusType,
  listErrorMessage, hasLoaded, hasData, dataPage, hasPendingSearch, handleSearch, handlePageChange, handleSaved, refreshUpdate,
  summary, summaryDateRange, summaryError, summaryLoading, summaryMetric, toggleSummaryMetric, handleDateRangeChange,
  syncLogs, syncLogsLoading, syncLogsTitle, syncLogsVisible, syncText, syncType,
  isInvoiceSyncing, resolveUncertain, validateAndSync,
  isInvoiceDeleting, usesRelatedInvoiceDeletion,
  hasActiveFilters, handleSizeChange, orderTypeTone, resetFilters, statusOptions,
  columnDefs, density, densityClass, isFullscreen, panelRef, toggleFullscreen, visibleColumns, visibleKeys,
} = listPage
const invoiceTable = ref(null)
const columnWidths = useInvoiceColumnWidths(invoiceTable, invoices, visibleColumns)
const router = useRouter(), route = useRoute()
const copyingInvoiceNos = ref(new Set())
const invoiceCopyTasks = new Map()
function resetInvoiceCopyFeedback() {
  for (const task of invoiceCopyTasks.values()) clearTimeout(task.timer)
  invoiceCopyTasks.clear()
  copyingInvoiceNos.value.clear()
}
onDeactivated(resetInvoiceCopyFeedback)
onUnmounted(resetInvoiceCopyFeedback)
async function copyInvoiceNo(invoiceNo) {
  if (copyingInvoiceNos.value.has(invoiceNo)) return
  const task = {}
  invoiceCopyTasks.set(invoiceNo, task)
  copyingInvoiceNos.value.add(invoiceNo)
  const copied = await copyText(invoiceNo)
  if (invoiceCopyTasks.get(invoiceNo) !== task) return
  const restore = () => {
    copyingInvoiceNos.value.delete(invoiceNo)
    invoiceCopyTasks.delete(invoiceNo)
  }
  if (copied) task.timer = setTimeout(restore, 800)
  else restore()
  notifyFeedback(copied ? 'success' : 'error', copied ? '复制成功' : '复制失败，请重试')
}
const editor = useInvoiceEditor({ onSaved: handleSaved })
const {
  drawerVisible, legacyVisible, customerLoading, customerOptions, salesUserOptions, selectedCustomer, customerRule,
  customerHasMore, loadMoreCustomers, privateOnlyCompany,
  canTogglePrivate, okkiBound, invoiceNoTaken, entryOptions, form, hairItems, accessoryItems,
  saveAndSyncSubmitting, quantityErrorRow, beforeEditorClose, closeEditor, confirmEditorClose, syncCompletionMessage,
  activeGroupKey, activeGroupName, groupCounts, createItemGroup, renameItemGroup, deleteItemGroup, moveRowsToGroup,
  linkedOperation, linkedBusy, linkedLoading, refreshLinked, retryLinked, recheckLinked, closeLinked, resolveLinked,
  accessoryOptions, accessoryLoading, formHairPrice, formLineDiscountTotal, formAccessoryAmount,
  formAccessoryDiscount, formBaseAmount, formTotal, lastOrderDate, settlementError, isProduction,
  searchCustomers, selectSyncedCustomer,
  onCustomerChange, onSalesUserChange, onCurrencyChange,  onInvoiceNoInput, onInvoiceNoBlur, openCreate, openEdit,
  applyScreenshotPreview,
  addBlankLine, copyLine, addAccessory, selectAccessory, removeAccessory, removeAccessories, searchAccessoryOptions,
  updateAccessoryTotal, removeLine, removeLines, loadLineOptions, onLineFilterChange, onCustomFieldChange,
  onPriceInput, onLineDiscountChange, updateLineTotal, appendImportedLines, saveDraft,
  saveAndSync, showIssues, markCustomerGradeTouched, markOkkiFlagTouched, onPaymentMethodChange, markHandlingFeeTouched,
  merchandiserOptions, previousInvoiceNo, formHairDiscountAbs, applyTotalDiscount,
  matchWholeOrderCustomer, applyWholeOrderPaste, openLegacyCreate,
} = editor
onBeforeRouteLeave(confirmEditorClose)
onDeactivated(() => { editor.cancelEntry(); drawerVisible.value = false; legacyVisible.value = false })
const linkedTaskActive = computed(() => linkedLoading.value || linkedBusy.value ||
  ['pending', 'running', 'failed', 'uncertain'].includes(linkedOperation.value?.status))
bindIssueHandler(showIssues)
const { pasteImportVisible, screenshotImportVisible, canPasteImport, pasteImportDisabledReason,
  appendPastedLines } = useInvoiceImportDialogs(form, appendImportedLines)
const wholeOrderPasteVisible = ref(false)
const lifecycleInvoiceId = ref(null)
const lifecycleRef = ref(null)
async function openLifecycle(row) {
  const invoiceId = row.id
  lifecycleInvoiceId.value = invoiceId
  await nextTick()
  if (lifecycleInvoiceId.value === invoiceId) lifecycleRef.value?.open()
}
watch(() => [route.path, route.query.edit, route.query.create], async ([path, id, type]) => {
  if (path !== '/invoice/manage') return
  if (/^[1-9]\d*$/.test(String(id || ''))) { await openEdit(Number(id)); if (route.path !== '/invoice/manage') return; await router.replace({ path: '/invoice/manage', query: {} }) }
  else if (['stock', 'production', 'presale'].includes(type)) { await openCreate(type); if (route.path !== '/invoice/manage') return; await router.replace({ path: '/invoice/manage', query: {} }) }
}, { immediate: true })
const drawerTitle = computed(() => {
  const typeLabel = orderTypeLabel(form.order_type)
  return form.id ? `编辑${typeLabel} ${form.invoice_no}` : `新建${typeLabel}`
})
</script>

<style scoped src="./invoice-manage.css"></style>
