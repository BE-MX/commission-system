/**
 * 备货分层矩阵（按销量规模 × 月度稳定性）的通俗中文说明，
 * 供主管看板矩阵格子与下钻抽屉共用，避免把 ABC/XYZ/CV 等统计术语直接丢给业务员。
 */
export const STOCK_MATRIX_META = {
  AX: {
    title: '主力稳单',
    action: '重点常备',
    desc: '销量贡献最大，而且每个月出单很稳定——最适合常年备足现货，尽量不断货。',
    tone: 'gold',
  },
  AY: {
    title: '主力波动',
    action: '旺季加备',
    desc: '销量大但有淡旺季起伏——按近期趋势动态调整补货，起量前提前排产。',
    tone: 'gold',
  },
  AZ: {
    title: '主力偶发',
    action: '备安全量',
    desc: '总销量高但多为偶发大单——留适量安全库存，大单提前向客户确认交期。',
    tone: 'success',
  },
  BX: {
    title: '腰部稳单',
    action: '常规补货',
    desc: '销量中等但出单稳定——按常规周期小批滚动补货，保持周转顺畅。',
    tone: 'success',
  },
  BY: {
    title: '腰部波动',
    action: '按需补货',
    desc: '销量中等且月度有起伏——控制单次备货量，优先跟单补齐。',
    tone: 'neutral',
  },
  BZ: {
    title: '腰部偶发',
    action: '谨慎少备',
    desc: '出单不连续、难预测——尽量少压现货，以接单排产为主。',
    tone: 'neutral',
  },
  CX: {
    title: '长尾稳单',
    action: '少量现货',
    desc: '单款体量小但有固定零星需求——仅保持极少量现货满足快发即可。',
    tone: 'neutral',
  },
  CY: {
    title: '长尾波动',
    action: '低位控制',
    desc: '体量小且不稳定——不再扩大备货，库存售完后按需补单。',
    tone: 'warn',
  },
  CZ: {
    title: '长尾偶发',
    action: '建议停备',
    desc: '销量极少或长期零动销且极难预测——建议停止备货，已有库存优先消化清理。',
    tone: 'warn',
  },
}
