# 手机订单发票实现记录

状态：本地候选，未提交，待调度主代理独立审查。

## 实现边界

同一 `/invoice/manage`，使用与 MainLayout 相同的 `(max-width: 640px)`，不增加生产路由，不修改导航。`InvoiceManage.vue` 保留桌面模板，创建的 `listPage` / `editor` 实例直接传给手机组件。`reactive(props.editor)` 仅解包同一实例里的 ref，不创建表单副本。

- 手机列表：六项概览与日期范围、新签/首返筛选、标签清除、筛选面板、排序、创建人/时间设置、加载更多、订单卡片。加载更多仅缓存成功页；权限变化清空所有缓存，操作后的刷新返回第一页，避免保留过期卡片。
- 行操作：逐项保留桌面的出现、权限、禁用条件；编辑/同步/履约直出，其余收入更多。回归测试用表达式 AST 对比全部 14 条命令及其祖先权限和出现条件。
- 全屏编辑：复用订单客户字段、物流渠道、结算、金额汇总、回款及底部提交权限/阻断规则。只改展示布局。Excel 粘贴有顶栏和产品区两个更多入口，继续要求客户与明确分组。
- 明细：卡片改价/数量走传入编辑器回调；规格底部面板、分组、批量删除/移动、库存不足/出库筛选、库存刷新和只读历史。生产单半成品函数从桌面表提取为共享函数；本地 SKU 卡片使用原本选择/金额函数。
- 详情：同一个 InvoiceDetailDialog 的 loader、进度、订单/出库/回款子面板；仅手机全屏与手机页脚切换，编辑操作回到共享编辑器。
- CSS 只作用于 invoice-mobile 容器与当前手机页面的弹层。颜色使用现有 tokens，控件热区 44px，金额 tabular-nums，减少动态效果时关闭移动效果。

## Deviations

- 不实现右滑手势返回，继续使用明确返回按钮与既有未保存修改确认。平板宽度大于 640px 保留桌面响应式布局。
- 明细底部面板沿用标准 760px 上限并限制为 92dvh，筛选面板为标准 640px 上限；不完全照搬原型的固定设备内动画。
- 结算/回款/详情内的单据表格继续使用既有子组件的横向滚动，手机重写的是指定外框和编辑明细表。复用对话框按窄屏约束宽度。
- 生产单半成品逻辑为避免复制，提取了一个共享 composable；两个 commerce-transition 组件仅增加手机展示选项，桌面默认路径不变。
- 没有新增 UI 动画；使用组件库既有弹层动效并将手机时长限制为 180ms，遵循减少动态效果偏好。

## 验证

- `npm --prefix frontend ci`：成功。
- `npm run build`：成功（既有 auth 静态/动态混合导入和大 chunk 提示仍存在）。
- `npm run test:invoice-layout`：10/10。
- `npm run test:invoice-settlement`：29/29。
- `npm run test:invoice-import`：13/13。
- `npm run test:invoice-screenshot`：4/4。
- `npm run test:invoice-read`：0/16；基线原文件复跑同样 16 项失败，测试 VM 的依赖桩与当前 useInvoiceManagePage 脱节。
- `npm run test:invoice-mobile`：9/9（断点监听/清理、全部操作权限条件、共享状态、两个 Excel 更多菜单、路线显隐、加载更多刷新、权限变化清缓存、模板编译、原生按钮不得提交表单）。
- `node --test tests/permissionMatrix.test.mjs`：5/5。
- 扩展运行全部 `tests/invoice*.test.mjs`：501 项，470 通过，31 失败；与 HEAD 文件临时副本对照，没有新增失败。副本中第 32 项失败是未复制 backend 文件导致的路径缺失，不计业务基线。
- 系统 `python3 scripts/check_conventions.py` 因 Python 3.9 不支持 UI 审计脚本的类型注解而失败；`uv run --python 3.12 --no-project python scripts/check_conventions.py` 通过，0 新增违规，仅保留已登记禁用按钮对比度提示。
- `uv run --python 3.12 --no-project python scripts/git_sweep.py --no-fetch`：完成，仅本地快照，未执行推送、合并或清理他人分支。
- Vite :3011，390×844 浏览器：列表/详情/编辑、三详情标签、明细底部面板、新建、1280px → 390px 切换，均无横向溢出和运行错误。使用临时隔离测试壳与模拟 API 响应，未用真实客户数据或后端写入；测试壳已从前端根目录移除。

## 尚未核验

真实后端保存/同步、不同真实权限账号、回款写入、文件上传、打印设备以及全套复用对话框的每条业务路径。独立审查由主代理在新上下文中执行，本实现子代理未再创建子代理。无 commit/push/分支操作、后端或数据库变更。

过程日志保留在忽略目录 `tmp/invoice-mobile/`，便于调度者复核。
