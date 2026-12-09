<template>
  <div class="customers-page">
    <div class="customers-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <el-alert class="membership-tip" type="info" :closable="false" show-icon title="会员等级默认按最近一次充值金额核定；管理员可「初始化」期初或「调整」临时覆盖，下一次充值会重新按金额核定。" />

    <DomesticDeliveryDialog ref="deliveryDialog" @changed="fetchList" />
    <div ref="panelRef" class="table-card customers-panel">
      <FilterBar ref="filtersRef" class="toolbar" :loading="listPageState.loading.value" :pending="listPageState.hasPendingSearch.value" @search="handleSearch" @reset="resetFilters"><el-input
          v-model="searchForm.keyword" placeholder="搜索编码 / 店名 / 联系人 / 电话" clearable
          prefix-icon="Search" class="filter-w-lg"
        />
<el-select v-model="searchForm.status" placeholder="状态" clearable class="filter-w-sm" >
          <el-option label="启用" :value="1" />
          <el-option label="停用" :value="0" />
        </el-select>
<el-select v-model="searchForm.province" placeholder="省份" filterable clearable class="filter-w-sm" @change="handleProvinceChange">
          <el-option v-for="province in options.provinces" :key="province" :label="province" :value="province" />
        </el-select>
<el-select v-model="searchForm.city" placeholder="城市" filterable clearable class="filter-w-sm" >
          <el-option v-for="city in options.cities" :key="city" :label="city" :value="city" />
        </el-select>
<template #advanced><el-select v-model="searchForm.customer_level" placeholder="客户等级" clearable class="filter-w-sm" >
          <el-option v-for="item in options.customer_level" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
<el-select v-model="searchForm.owner_user_id" placeholder="归属销售" filterable clearable class="filter-w-sm" >
          <el-option v-for="item in options.owners" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
</template></FilterBar>
      <el-tabs v-model="searchForm.owner_scope" class="customer-tabs" @tab-change="handleSearch">
        <el-tab-pane label="私海客户" name="private" />
        <el-tab-pane label="公海客户" name="public" />
      </el-tabs>
      <!-- 操作行：主操作按钮组 + TableTools 四图标（Action Bar Spec） -->
      <div class="action-bar">
        <GlassButton v-permission="'domestic:write'" variant="primary" left-icon="Plus" @click="openDialog()">新增客户</GlassButton>
        <GlassButton v-permission="'domestic:admin'" variant="secondary" left-icon="Upload" @click="openImport">导入客户</GlassButton>
        <TableTools
          v-model:visible-keys="visibleKeys" v-model:density="density"
          :columns="columnDefs" :fullscreen="isFullscreen"
          @refresh="fetchList" @fullscreen="toggleFullscreen"
        />
      </div>
      <ListPageStatus v-if="listPageState.hasData.value" :error="listPageState.errorMessage.value" :loading="listPageState.loading.value" :has-data="listPageState.hasData.value" :data-page="listPageState.dataPage.value" @retry="fetchList" />
<el-table ref="tableRef" :data="list" :height="isFullscreen ? undefined : tableHeight" scrollbar-always-on v-loading="loading" border class="list-table" :class="densityClass" style="width: 100%" @sort-change="sortTable" v-sticky-scrollbar>
        <template #empty><ListPageStatus :error="listPageState.errorMessage.value" :loading="listPageState.loading.value" :has-data="false" @retry="fetchList">
          <el-empty :image-size="96" :description="hasCustomerFilters ? '没有符合条件的记录' : '暂无数据'">
            <GlassButton v-if="hasCustomerFilters" left-icon="RefreshLeft" @click="resetFilters">重置筛选</GlassButton>
          </el-empty>
        </ListPageStatus></template>
        <el-table-column prop="shop_name" label="客户店名" min-width="160" fixed="left" show-overflow-tooltip sortable="custom" />
        <el-table-column v-if="visibleKeys.includes('custom_code')" prop="custom_code" label="客户编码" min-width="110" show-overflow-tooltip sortable="custom" />
        <el-table-column v-if="visibleKeys.includes('customer_level')" label="客户等级" min-width="120" prop="customer_level" sortable="custom">
          <template #default="{ row }">
            <StatusBadge v-if="row.customer_level" size="small" effect="plain" type="warning">{{ row.customer_level }}</StatusBadge>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('lifecycle_status')" label="客户状态" min-width="100" prop="lifecycle_status" sortable="custom">
          <template #default="{ row }">
            <StatusBadge v-if="row.lifecycle_status" size="small" effect="plain"
              :type="{ 活跃: 'success', 潜在: 'warning', 沉默: 'info', 流失: 'danger' }[row.lifecycle_status] || 'info'">
              {{ row.lifecycle_status }}
            </StatusBadge>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('owner')" prop="owner_name" label="归属销售" min-width="100" show-overflow-tooltip sortable="custom">
          <template #default="{ row }">{{ row.owner_name || '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('customer_source')" prop="customer_source" label="客户来源" min-width="110" show-overflow-tooltip sortable="custom">
          <template #default="{ row }">{{ row.customer_source || '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('store_type')" prop="store_type" label="门店类型" min-width="130" show-overflow-tooltip sortable="custom">
          <template #default="{ row }">{{ row.store_type || '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('membership')" label="会员等级" min-width="140" prop="membership_level" sortable="custom">
          <template #default="{ row }"><StatusBadge size="small" effect="plain">{{ row.membership_label }}</StatusBadge></template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('last_recharge')" label="最近充值" min-width="120" show-overflow-tooltip prop="last_recharge_amount" sortable="custom">
          <template #default="{ row }">{{ row.last_recharge_amount != null ? `${formatMoney(Number(row.last_recharge_amount), { currency: 'CNY', currencyDisplay: 'narrowSymbol' })}` : '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('last_recharged_at')" label="最近充值时间" min-width="170" show-overflow-tooltip prop="last_recharged_at" sortable="custom">
          <template #default="{ row }">{{ row.last_recharged_at || '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('region')" label="省 / 市" min-width="130" show-overflow-tooltip prop="province" sortable="custom">
          <template #default="{ row }">{{ [row.province, row.city].filter(Boolean).join(' / ') || '-' }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('contact')" prop="contact" label="联系人" min-width="100" show-overflow-tooltip sortable="custom" />
        <el-table-column v-if="visibleKeys.includes('phone')" prop="phone" label="电话" min-width="130" show-overflow-tooltip sortable="custom" />
        <el-table-column v-if="visibleKeys.includes('totals')" label="累计订单 / 销售额" min-width="150" prop="total_sales_amount" sortable="custom">
          <template #default="{ row }">
            <template v-if="row.total_order_count != null || row.total_sales_amount != null">
              {{ row.total_order_count ?? '-' }} 单 / {{ formatMoney(Number(row.total_sales_amount || 0), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}
            </template>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('order_count')" prop="order_count" label="订单数" min-width="90" sortable="custom" />
        <el-table-column v-if="visibleKeys.includes('settle_mode')" label="结算方式" min-width="150" prop="settle_mode" sortable="custom">
          <template #default="{ row }">
            <StatusBadge size="small" :type="row.settle_mode === 'credit' ? 'warning' : 'info'" effect="plain">
              {{ row.settle_mode_label || '先充值后下单' }}
            </StatusBadge>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('balance')" label="账户净额（含未发货）" min-width="110" align="right" prop="balance" sortable="custom">
          <template #default="{ row }">
            <span v-if="Number(row.balance || 0) < 0" class="debt-value">订单未结 {{ formatMoney(Math.abs(Number(row.balance)), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</span>
            <span v-else class="balance-value">{{ formatMoney(Number(row.balance || 0), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('status')" label="状态" min-width="110" prop="status" sortable="custom">
          <template #default="{ row }">
            <StatusBadge size="small" :value="row.status" :dictionary="ENABLED_STATUS" effect="plain" />
          </template>
        </el-table-column>
        <el-table-column class-name="table-action-column" label="操作" min-width="230" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <GlassButton v-permission="'domestic_followup:read'" variant="link" left-icon="ChatDotRound" @click="openFollowup(row)">跟进</GlassButton>
              <GlassButton v-if="!row.owner_user_id && row.status === 1" v-permission="'domestic:write'" variant="link" left-icon="Pointer"
                           :loading="claimingId === row.id" @click="handleClaim(row)">认领</GlassButton>
              <template v-if="canOperateCustomer(row)">
              <GlassButton v-any-permission="['domestic:read', 'domestic:write', 'domestic:recharge', 'domestic:admin']" variant="link" left-icon="Van" @click="deliveryDialog.open(row)">交付对账</GlassButton>
              <GlassButton v-permission="'domestic:write'" variant="link" left-icon="Edit" @click="openDialog(row)">编辑</GlassButton>
              <GlassButton v-any-permission="['domestic:recharge', 'domestic:admin']" variant="link" left-icon="Tickets" @click="openLedger(row)">流水</GlassButton>
              <div v-any-permission="['domestic:write', 'domestic:recharge', 'domestic:admin']" class="customer-more">
                <el-dropdown trigger="click" placement="bottom-end">
                  <GlassButton left-icon="MoreFilled" variant="link" right-icon="ArrowDown">更多</GlassButton>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <div v-permission="'domestic:write'" role="none">
                        <el-dropdown-item icon="SwitchButton" @click="toggleStatus(row)">{{ row.status ? '停用' : '启用' }}</el-dropdown-item>
                      </div>
                      <div v-any-permission="['domestic:recharge', 'domestic:admin']" role="none">
                        <el-dropdown-item icon="Wallet" @click="openRecharge(row)">充值</el-dropdown-item>
                      </div>
                      <div v-if="!row.initialized" v-any-permission="['domestic:recharge', 'domestic:admin']" role="none">
                        <el-dropdown-item icon="CirclePlus" @click="openInit(row)">初始化</el-dropdown-item>
                      </div>
                      <div v-any-permission="['domestic:recharge', 'domestic:admin']" role="none">
                        <el-dropdown-item icon="EditPen" @click="openAdjust(row)">调整</el-dropdown-item>
                      </div>
                      <div v-permission="'domestic:admin'" role="none">
                        <el-dropdown-item icon="Delete" class="customer-delete-action" @click="handleDelete(row)">删除</el-dropdown-item>
                      </div>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
              </template>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-model:current-page="page" v-model:page-size="pageSize" :total="total"
        :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next"
        class="pager" @current-change="handlePageChange" @size-change="handleSizeChange"
      />
    </div>

    <el-dialog v-model="dialog.visible" :title="dialog.id ? '编辑客户' : '新增客户'" width="640px">
      <el-form label-position="top" :model="dialog">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户编码" :required="!dialog.id">
              <el-input v-model="dialog.custom_code" maxlength="64" :placeholder="dialog.id ? '自定义，可不填' : '请输入客户编码'" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户店名" required>
              <el-input v-model="dialog.shop_name" placeholder="如：马姐假发" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="联系人" :required="!dialog.id"><el-input v-model="dialog.contact" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="手机号" :required="!dialog.id"><el-input v-model="dialog.phone" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="省份 / 城市" :required="!dialog.id">
          <el-cascader
            v-model="dialog.region" :options="chinaRegions" :props="{ expandTrigger: 'hover' }"
            filterable clearable placeholder="选择省份 / 城市" style="width: 100%"
          />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="归属销售" :required="!dialog.id">
              <el-select v-model="dialog.owner_user_id" filterable clearable style="width: 100%">
                <el-option v-for="opt in options.owners" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户来源" :required="!dialog.id">
              <el-select v-model="dialog.customer_source" clearable style="width: 100%">
                <el-option v-for="opt in options.customer_source" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <p v-if="followupOwner" class="muted followup-owner-note">
          当前跟进人 {{ followupOwner.assignee_name || '待分配' }}。保存归属销售后，当前跟进安排继续有效。
        </p>
        <el-form-item label="提成分配">
          <DomesticCommissionEditor v-if="dialog.id" v-model="dialog.commission_allocations" :owners="options.owners" />
          <span v-else class="muted">保存后自动为所选归属销售配置 4% 提成，无需手动添加。</span>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="客户等级" :required="!dialog.id">
              <el-select v-model="dialog.customer_level" clearable style="width: 100%">
                <el-option v-for="opt in options.customer_level" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户状态" :required="!dialog.id">
              <el-select v-model="dialog.lifecycle_status" clearable style="width: 100%">
                <el-option v-for="opt in options.lifecycle_status" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="门店类型" :required="!dialog.id">
              <el-select v-model="dialog.store_type" clearable style="width: 100%">
                <el-option v-for="opt in options.store_type" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="首次联系" :required="!dialog.id">
              <el-date-picker v-model="dialog.first_contact_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="首次下单" :required="!dialog.id">
              <el-date-picker v-model="dialog.first_order_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="最近下单" :required="!dialog.id">
              <el-date-picker v-model="dialog.last_order_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="累计订单数">
              <el-input-number v-model="dialog.total_order_count" :min="0" :precision="0" style="width: 100%" placeholder="历史档案口径" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="累计销售额">
              <el-input-number v-model="dialog.total_sales_amount" :min="0" :precision="2" :step="1000" style="width: 100%" placeholder="历史档案口径" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="收货地址">
          <el-input v-model="dialog.address" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="结算方式" required>
          <el-radio-group v-model="dialog.settle_mode">
            <el-radio-button value="prepay">先充值后下单</el-radio-button>
            <el-radio-button value="credit">先下单后付款</el-radio-button>
          </el-radio-group>
          <div class="preview-hint" style="margin-left: 0">先下单后付款：下单不校验余额，欠款记为负余额，充值后自动冲抵</div>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="dialog.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" @click="dialog.visible = false">取消</GlassButton>
        <GlassButton variant="primary" :loading="saving" @click="save">确定</GlassButton>
      </template>
    </el-dialog>

    <el-dialog v-model="importDialog.visible" title="导入客户（莱莎客户信息录入表）" width="640px">
      <el-alert type="info" show-icon :closable="false" class="tips"
        title="按客户编码更新已有客户；同店名不同编码的只补空档并保留先导入的归属。财务字段（余额/会员等级）导入不改动。" />
      <AppUpload
        v-model="importDialog.files" :upload-fn="doImport" accept=".xlsx"
        :show-list="false" :limit="1" button-text="选择 xlsx 文件导入"
      />
      <template v-if="importDialog.result">
        <el-result
          icon="success" class="import-result"
          :title="`新建 ${importDialog.result.created}，更新 ${importDialog.result.updated}，合并同名 ${importDialog.result.merged}`"
          :sub-title="`失败 ${importDialog.result.errors?.length || 0} 条，解析跳过 ${importDialog.result.skipped?.length || 0} 条，数据警告 ${importDialog.result.warnings?.length || 0} 条`"
        />
        <el-scrollbar v-if="(importDialog.result.errors?.length || 0) + (importDialog.result.collisions?.length || 0) + (importDialog.result.warnings?.length || 0) > 0" max-height="220px">
          <div v-for="(item, i) in importDialog.result.errors" :key="`e${i}`" class="import-line error">
            {{ item.row }}：{{ item.reason }}
          </div>
          <div v-for="(item, i) in importDialog.result.warnings" :key="`w${i}`" class="import-line warning">
            {{ item.sheet }}第{{ item.row_no }}行[{{ item.code }}]：{{ item.reason }}
          </div>
          <div v-for="(item, i) in importDialog.result.collisions" :key="`c${i}`" class="import-line">
            {{ item.row }}：{{ item.reason }}
          </div>
        </el-scrollbar>
      </template>
      <template #footer>
        <GlassButton variant="ghost" @click="importDialog.visible = false">关闭</GlassButton>
      </template>
    </el-dialog>

    <el-dialog v-model="rechargeDialog.visible" title="客户充值（提交后需审核）" width="480px">
      <el-alert type="info" show-icon :closable="false" class="tips" title="充值审核通过后，将按本次充值金额重新核定会员等级，覆盖当前等级（含人工调整）；不足 1 万元会变为非会员。" />
      <el-form label-position="top">
        <el-form-item label="客户"><strong>{{ rechargeDialog.customer?.shop_name }}</strong></el-form-item>
        <el-form-item label="当前余额">{{ formatMoney(Number(rechargeDialog.customer?.balance || 0), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</el-form-item>
        <el-form-item label="充值金额" required>
          <el-input-number v-model="rechargeDialog.amount" :min="0.01" :precision="2" :step="100" style="width: 100%" />
        </el-form-item>
        <el-form-item label="充值后会员">
          <StatusBadge effect="plain">{{ membershipPreview(rechargeDialog.amount) }}</StatusBadge>
          <span class="preview-hint">仅按本次充值金额计算</span>
        </el-form-item>
        <el-form-item label="转账凭证" required>
          <AppUpload v-if="!rechargeDialog.saving" :key="rechargeDialog.requestId"
            :model-value="rechargeDialog.voucherList" :upload-fn="selectRechargeVoucher"
            @update:model-value="onRechargeVoucherChange" transfer :limit="1" :max-size-mb="20"
            accept="image/jpeg,image/png,image/webp,application/pdf" button-text="选择图片 / PDF" />
          <span class="preview-hint">银行流水或转账截图，必填，不超过 20MB</span>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="rechargeDialog.remark" type="textarea" :rows="2" maxlength="500" placeholder="如：银行转账到账" />
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" @click="rechargeDialog.visible = false">取消</GlassButton>
        <GlassButton variant="primary" :loading="rechargeDialog.saving" @click="confirmRecharge">提交审核</GlassButton>
      </template>
    </el-dialog>

    <el-dialog v-model="initDialog.visible" title="期初初始化（仅一次）" width="480px">
      <el-alert type="warning" show-icon :closable="false" class="tips" title="只适用于还没有任何资金流水的新建档客户；已有流水请用「调整」。" />
      <el-form label-position="top">
        <el-form-item label="客户"><strong>{{ initDialog.customer?.shop_name }}</strong></el-form-item>
        <el-form-item label="期初余额">
          <el-input-number v-model="initDialog.balance" :min="0" :precision="2" :step="100" style="width: 100%" />
        </el-form-item>
        <el-form-item label="会员等级">
          <el-select v-model="initDialog.membership_level" style="width: 100%">
            <el-option v-for="opt in membershipOptions" :key="opt.label" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="initDialog.remark" type="textarea" :rows="2" maxlength="500" placeholder="如：老客户线下余额迁入" />
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" @click="initDialog.visible = false">取消</GlassButton>
        <GlassButton variant="primary" :loading="initDialog.saving" @click="confirmInit">确认初始化</GlassButton>
      </template>
    </el-dialog>

    <el-dialog v-model="adjustDialog.visible" title="临时调整余额 / 等级（提交后需审核）" width="480px" align-center
      :close-on-click-modal="!adjustDialog.saving" :close-on-press-escape="!adjustDialog.saving" :show-close="!adjustDialog.saving">
      <el-alert type="warning" show-icon :closable="false" class="tips" title="余额正数加、负数减；等级覆盖是临时的，下一次充值会按金额重新核定。提交后进入审核，审核通过才生效。" />
      <el-form label-position="top" :disabled="adjustDialog.saving" @paste="adjustVoucherUpload?.paste($event)">
        <el-form-item label="客户"><strong>{{ adjustDialog.customer?.shop_name }}</strong></el-form-item>
        <el-form-item label="当前状态">
          <span>{{ adjustDialog.customer?.membership_label }} · 余额 {{ formatMoney(Number(adjustDialog.customer?.balance || 0), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</span>
        </el-form-item>
        <el-form-item label="余额调整">
          <el-input-number v-model="adjustDialog.amount" :precision="2" :step="50" style="width: 100%" />
          <span class="preview-hint">0 表示不动余额</span>
        </el-form-item>
        <el-form-item label="会员等级">
          <el-select v-model="adjustDialog.membership_level" style="width: 100%">
            <el-option label="不修改" value="__keep__" />
            <el-option v-for="opt in membershipOptions" :key="opt.label" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="调整原因" required>
          <el-input v-model="adjustDialog.remark" type="textarea" :rows="2" maxlength="500" placeholder="必填：为什么调，如「多扣退回」「老板特批至尊」" />
        </el-form-item>
        <el-form-item label="凭证图片（选填）">
          <AdjustmentVoucherUpload v-if="adjustDialog.visible" ref="adjustVoucherUpload" v-model="adjustDialog.vouchers"
            v-model:uploading="adjustDialog.uploading" :customer-id="adjustDialog.customer.id" :disabled="adjustDialog.saving" />
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" :disabled="adjustDialog.saving" @click="adjustDialog.visible = false">取消</GlassButton>
        <GlassButton variant="primary" :disabled="adjustDialog.uploading" :loading="adjustDialog.saving" @click="confirmAdjust">提交审核</GlassButton>
      </template>
    </el-dialog>

    <DetailDrawer v-model="ledgerDrawer.visible" :title="`${ledgerDrawer.customer?.shop_name || ''} · 资金流水`" width="760px">
      <ListPageStatus v-if="ledgerState.hasData.value" :error="ledgerState.errorMessage.value" :loading="ledgerDrawer.loading" :has-data="true" :data-page="ledgerState.dataPage.value" @retry="loadLedger()" />
      <el-table :data="ledgerDrawer.items" v-loading="ledgerDrawer.loading" border size="small" class="list-table" @sort-change="listPageState.sortLedger" v-sticky-scrollbar>
        <template #empty><ListPageStatus :error="ledgerState.errorMessage.value" :loading="ledgerDrawer.loading" @retry="loadLedger()"><el-empty description="暂无余额流水" :image-size="96" /></ListPageStatus></template>
        <el-table-column prop="created_at" label="时间" min-width="150" sortable="custom" />
        <el-table-column label="类型" prop="transaction_type" sortable="custom" min-width="100">
          <template #default="{ row }">{{ ledgerTypeLabel[row.transaction_type] || row.transaction_type }}</template>
        </el-table-column>
        <el-table-column label="变动" prop="amount" sortable="custom" min-width="100" align="right">
          <template #default="{ row }"><span :class="row.amount >= 0 ? 'amount-in' : 'amount-out'">{{ row.amount >= 0 ? '+' : '' }}{{ formatMoney(Number(row.amount), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</span></template>
        </el-table-column>
        <el-table-column label="余额" prop="balance_after" sortable="custom" min-width="100" align="right">
          <template #default="{ row }">{{ formatMoney(Number(row.balance_after), { currency: 'CNY', currencyDisplay: 'narrowSymbol' }) }}</template>
        </el-table-column>
        <el-table-column prop="domestic_no" label="关联订单" min-width="130" sortable="custom" />
        <el-table-column prop="remark" label="说明" min-width="180" show-overflow-tooltip sortable="custom" />
        <el-table-column label="凭证" min-width="122" :sortable="false">
          <template #default="{ row }">
            <AdjustmentVoucherPreview v-if="row.adjustment_voucher_count" :count="row.adjustment_voucher_count"
              :load="(index, signal) => fetchLedgerAdjustmentVoucher(ledgerDrawer.customer.id, row.id, index, signal)" />
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_by_name" label="操作人" min-width="90" sortable="custom" />
      </el-table>
      <el-pagination :page-sizes="[20, 50, 100]"
        v-model:current-page="ledgerDrawer.page" v-model:page-size="ledgerDrawer.pageSize" :total="ledgerDrawer.total"
        layout="total, sizes, prev, pager, next" class="ledger-pager pager" @current-change="loadLedger" @size-change="changeLedgerSize"
      />
    </DetailDrawer>
  </div>
</template>

<script setup>
import DomesticCommissionEditor from './components/DomesticCommissionEditor.vue'
import { computed, ref, watch } from 'vue'
const deliveryDialog = ref(null)

import DomesticDeliveryDialog from './components/DomesticDeliveryDialog.vue'

import { ENABLED_STATUS } from '@/utils/status'
import { useRouter } from 'vue-router'
import { formatMoney } from '../../utils/money.js'

/** 内贸客户管理。下单页可就地新建客户，这里做集中维护；逻辑在 composables/useDomesticCustomers.js。 */
import { CHINA_REGIONS } from '@/data/chinaRegions'
import { followupApi } from '@/api/domesticFollowup'
import { fetchLedgerAdjustmentVoucher } from '@/api/domestic'
import { useAuthStore } from '@/stores/auth'
import AppUpload from '@/components/AppUpload.vue'
import GlassButton from '@/components/GlassButton.vue'
import TableTools from '@/components/TableTools.vue'
import { useTableView } from '@/composables/useTableView'
import { useOrderTableHeight } from './composables/useOrderTableHeight'
import { useDomesticCustomers } from './composables/useDomesticCustomers'
import { customersColumnDefs as columnDefs } from './domesticTableColumns'
import AdjustmentVoucherUpload from './components/AdjustmentVoucherUpload.vue'
import AdjustmentVoucherPreview from './components/AdjustmentVoucherPreview.vue'

const chinaRegions = CHINA_REGIONS
const router = useRouter()
const auth = useAuthStore()
const adjustVoucherUpload = ref(null)
// t 只为让同一客户重复点击也产生新路由，工作台据此重新打开时间线
const openFollowup = row => router.push({ path: '/domestic/followups', query: { customer: row.id, t: Date.now() } })
const { tableRef, filtersRef, tableHeight } = useOrderTableHeight()

const { density, densityClass, visibleKeys, panelRef, isFullscreen, toggleFullscreen } =
  useTableView('domestic-customers', columnDefs)

const listPageState = useDomesticCustomers()
const {
  loading, list, total, page, pageSize, searchForm,
  fetchList, handleSearch, handlePageChange, handleSizeChange,
  canOperateCustomer, handleProvinceChange, resetFilters, claimingId, handleClaim,
  saving, dialog, options, openDialog, save,
  rechargeDialog, openRecharge, confirmRecharge,
  selectRechargeVoucher, onRechargeVoucherChange,
  initDialog, openInit, confirmInit,
  adjustDialog, openAdjust, confirmAdjust,
  ledgerState, ledgerDrawer, ledgerTypeLabel, openLedger, loadLedger, changeLedgerSize,
  importDialog, openImport, doImport,
  toggleStatus, handleDelete, membershipOptions,
  membershipPreview,
} = listPageState

const followupOwner = ref(null)
watch(() => dialog.visible && auth.hasPermission('domestic_followup:read') ? dialog.id : null, async (id, _, onCleanup) => {
  followupOwner.value = null
  if (!id) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const row = await followupApi.customerSummary(id, { signal: controller.signal })
    if (!controller.signal.aborted && row.responsibility_version) followupOwner.value = row
  } catch {
    // Customer management and follow-up visibility are granted separately.
  }
}, { flush: 'sync' })

const hasCustomerFilters = computed(() => Boolean(
  listPageState.appliedSearchForm.value.keyword || (listPageState.appliedSearchForm.value.status !== '' && listPageState.appliedSearchForm.value.status != null) || listPageState.appliedSearchForm.value.province || listPageState.appliedSearchForm.value.city
  || listPageState.appliedSearchForm.value.customer_level || listPageState.appliedSearchForm.value.owner_user_id,
))
function sortTable({ prop, order }) { return listPageState.handleSortChange({ sort_field: order ? prop : undefined, sort_order: order === 'ascending' ? 'asc' : order === 'descending' ? 'desc' : undefined }) }
</script>

<style scoped>
.customers-page { position: relative; }
.customers-aurora { inset: -24px -28px; }
.customers-page .customers-panel { position: relative; z-index: 1; }
.followup-owner-note { margin: 0 0 12px; }

.membership-tip { margin-bottom: 12px; position: relative; z-index: 1; }

.customers-panel {
  border: 1px solid var(--dash-glass-border);
  border-radius: var(--dash-card-radius);
  background: var(--dash-glass-bg);
  box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight);
}

.customers-panel :deep(.el-table) {
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: rgba(255, 255, 255, 0.5);
  --el-table-row-hover-bg-color: rgba(255, 255, 255, 0.7);
  background: transparent;
}

.customer-tabs { padding: 0 16px; --el-color-primary: var(--color-primary); }
.customer-tabs :deep(.el-tabs__header) { margin-bottom: 0; }

.customers-panel :deep(.el-table-fixed-column--left),
.customers-panel :deep(.el-table-fixed-column--right) { background-color: rgba(249, 244, 234, 0.97); }
.customers-panel :deep(th.el-table-fixed-column--left),
.customers-panel :deep(th.el-table-fixed-column--right) { background-color: rgba(246, 239, 226, 0.98); }

.customers-panel :deep(.el-table__body tr:hover > td.el-table-fixed-column--left),
.customers-panel :deep(.el-table__body tr:hover > td.el-table-fixed-column--right) { background-color: rgba(245, 236, 220, 0.98); }
.customers-panel :deep(.list-table .el-table__body td.el-table__cell) { padding: 4px 0; }
.customers-panel :deep(.list-table .el-table__header th.el-table__cell) { padding: 8px 0; }
.customers-panel :deep(.el-table .cell) { padding: 0 8px; line-height: 20px; white-space: nowrap; }
.customer-more { display: flex; align-items: center; flex: 0 0 auto; }
.customer-delete-action { color: var(--el-color-danger); }

.ledger-pager { margin: 12px; justify-content: flex-end; }
.balance-value { color: var(--el-color-success); font-weight: 600; }
.debt-value { color: var(--el-color-danger); font-weight: 600; }
.amount-in { color: var(--el-color-success); font-weight: 600; }
.amount-out { color: var(--el-color-danger); font-weight: 600; }
.muted, .preview-hint { color: var(--el-text-color-secondary); font-size: 12px; }
.preview-hint { margin-left: 8px; }
.tips { margin-bottom: 12px; }
.import-result { padding: 8px 0; }
.import-line { font-size: 12px; color: var(--el-text-color-secondary); padding: 3px 0; }
.import-line.error { color: var(--el-color-danger); }
.import-line.warning { color: var(--el-color-warning); }
</style>
