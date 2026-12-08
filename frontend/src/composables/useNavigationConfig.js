import { computed, effectScope, onScopeDispose, ref } from 'vue'
import * as icons from '@element-plus/icons-vue'
import { getEffectiveNavigationConfig } from '@/api/navigation'
import { MENU_GROUPS, NAV_ENTRIES } from '@/config/navigation'
import { accessibleNavigationSections } from '@/views/layout/navigationSearch'
import { useScopedPolling } from './useForegroundPolling'

const effective = ref(null)
const error = ref('')
let scope, consumers = 0
export const navigationDisplayConfig = effective

export function navigationRouteTitle(name, fallback) {
  const node = effective.value?.nodes?.find(item => item.id === name)
  return node?.titleSync && node.label ? node.label : fallback
}

export function useNavigationConfig(auth, commercePhase) {
  consumers++
  if (!scope) {
    scope = effectScope(true)
    scope.run(() => useScopedPolling({
      auth,
      allowed: () => !!auth.user?.id,
      intervalMs: 60000,
      changeEvent: 'ark-navigation-updated',
      load: async signal => {
        const { data: payload } = await getEffectiveNavigationConfig({ signal })
        if (!Array.isArray(payload?.nodes)) throw new Error('Invalid navigation configuration')
        return payload
      },
      apply: payload => { effective.value = payload; error.value = '' },
      reset: () => {
        effective.value = null; error.value = ''
      },
      onError: () => { error.value = '导航配置暂未更新，正在使用上次有效配置' },
    }))
  }
  onScopeDispose(() => { if (--consumers === 0) { scope.stop(); scope = null } })
  const sections = computed(() => accessibleNavigationSections(NAV_ENTRIES, MENU_GROUPS, auth,
    { commercePhase: commercePhase.value }, effective.value?.nodes, icons))
  return { sections, error, effective }
}
