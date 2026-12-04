export function withPortalConfiguration(access) {
  const count = access.catalog_item_ids?.length || 0
  return {
    catalog_summary: { granted_count: count, visible_count: count, retained_count: 0, published_total: count, families: [] },
    price_summary: {
      method: access.capabilities?.can_view_price ? 'standard' : 'hidden',
      specific_count: 0, without_specific_count: count, missing_specific_count: 0, without_standard_count: 0,
      has_customer_rule: false, rule: null, markup: null,
    },
    note_summary: { count: 0, latest: null },
    notes: [],
    ...access,
    ...(access.accounts ? { accounts: { active_count: 0, ...access.accounts } } : {}),
  }
}
