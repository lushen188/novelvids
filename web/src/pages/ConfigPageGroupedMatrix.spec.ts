import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import AppButton from '@/components/AppButton.vue'
import AppSelect from '@/components/AppSelect.vue'
import ConfigPage from './ConfigPage.vue'
import { api } from '@/api'
import { useAuthStore } from '@/features/auth/authStore'
import { formatGroupRateBadge, toGroupedSelectOption } from '@/shared/groupedModelOptions'

vi.mock('@/shared/notice', () => ({ notice: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

describe('ConfigPage 2-pane grouped matrix & grouped AppSelect', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('renders 2-pane channel group sidebar, multi-line group banner, whole-group toggle, search, and default star pinning', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore(pinia)
    auth.$patch({
      enabled: true,
      deploymentRole: 'studio',
      user: { id: 1, username: 'admin', nickname: 'Admin', avatar_url: '', is_super_admin: true },
    })

    vi.spyOn(api, 'enums').mockResolvedValue({
      data: { ai_task_type: [{ value: 4, label: '视频生成' }], image_model_type: [], video_model_type: [] },
    } as never)
    vi.spyOn(api, 'generationCapabilities').mockResolvedValue({ data: { image: {}, video: {} } } as never)

    const items = [
      {
        id: 101,
        name: '即梦 SD 2.5 视频',
        model: 'jm8-sd-2.5',
        task_type: 4,
        task_types: [4],
        api_protocol: 'novelvids',
        is_active: true,
        is_default: true,
        concurrency: 3,
        group_id: 29,
        group_key: 'grp-29',
        group_name: '即梦 JM SD 2.5 / Flash 视频 · 按秒（官方1.8折）',
        group_multiplier: 0.18,
        group_description: '【按秒计费 · 官方约1.8折】\n• 720p ¥0.25/秒\n• 1080p ¥0.70/秒',
        pricing: { type: 'video', currency: 'CNY', billing_unit: 'second', prices: { '720p': 0.25, '1080p': 0.7 } },
      },
      {
        id: 102,
        name: 'HappyWan 万相 2.6',
        model: 'happywan-2.6-i2v',
        task_type: 4,
        task_types: [4],
        api_protocol: 'novelvids',
        is_active: true,
        is_default: false,
        concurrency: 3,
        group_id: 30,
        group_key: 'grp-30',
        group_name: 'HappyWan 万相视频 · 按秒（官方3折）',
        group_multiplier: 0.3,
        group_description: '【按秒计费 · 官方约3折】\n• 720p ¥0.20/秒',
        pricing: { type: 'video', currency: 'CNY', billing_unit: 'second', prices: { '720p': 0.2 } },
      },
    ]
    vi.spyOn(api, 'configs').mockResolvedValue({ data: { items } } as never)
    const setDefaultSpy = vi.spyOn(api, 'setDefaultConfig').mockResolvedValue({ data: { ...items[1], is_default: true } } as never)
    const toggleGroupSpy = vi.spyOn(api, 'toggleConfigGroup').mockResolvedValue({ data: { group_key: 'grp-29', updated: 1, is_active: false } } as never)

    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/settings', component: ConfigPage }] })
    const wrapper = mount(ConfigPage, { global: { plugins: [pinia, router], components: { AppButton } } })
    await flushPromises()


    await wrapper.get('.model-category-card.is-video').trigger('click')
    await flushPromises()

    // 2-pane sidebar shows 2 channel groups
    expect(wrapper.find('.group-sidebar').exists()).toBe(true)
    expect(wrapper.findAll('.group-nav-item')).toHaveLength(3) // 全部 + 2 groups
    expect(wrapper.findAll('.model-config-card')).toHaveLength(2)
    expect(wrapper.text()).toContain('720p ¥0.25/秒')

    // Pin HappyWan as default
    await wrapper.get('[aria-label="设为默认 HappyWan 万相 2.6"]').trigger('click')
    await flushPromises()
    expect(setDefaultSpy).toHaveBeenCalledWith(102)
    expect(wrapper.findAll('.model-config-card')[0]!.text()).toContain('HappyWan 万相 2.6')
    expect(wrapper.findAll('.model-config-card')[0]!.text()).toContain('默认首选')

    // Filter by group #29 and toggle whole group off
    const grp29Btn = wrapper.findAll('.group-nav-item').find(btn => btn.text().includes('即梦 JM SD 2.5'))!
    await grp29Btn.trigger('click')
    expect(wrapper.find('.group-detail-banner').exists()).toBe(true)
    expect(wrapper.get('.group-detail-banner__desc').text()).toContain('720p ¥0.25/秒')
    expect(wrapper.findAll('.model-config-card')).toHaveLength(1)

    const disableGroupBtn = wrapper.findAll('.group-detail-banner button').find(btn => btn.text().includes('停用整组'))!
    await disableGroupBtn.trigger('click')
    await flushPromises()
    expect(toggleGroupSpy).toHaveBeenCalledWith('grp-29', false)

    wrapper.unmount()
  })

  it('filters grouped AppSelect options by group pill and displays exact 0.075x / 0.33x multipliers', async () => {
    expect(formatGroupRateBadge('ChatGPT 对话 · 原生特惠不降智', 0.075)).toBe('0.075x 倍率')
    expect(formatGroupRateBadge('Gemini 4 Ultra 对话 · 正价高稳', 1.125)).toBe('1.125x 倍率')
    expect(formatGroupRateBadge('即梦 JM SD 2.5 / Flash 视频 · 按秒（官方1.8折）', 0.18)).toBe('0.18x 倍率')

    const options = [
      toGroupedSelectOption({
        id: 1,
        name: 'gpt-6.1-sol',
        model: 'gpt-6.1-sol',
        group_key: 'grp-4',
        group_name: 'ChatGPT 对话 · 原生特惠不降智',
        group_multiplier: 0.075,
        is_default: true,
        pricing: { type: 'text', input_price_per_1m: 0.15, output_price_per_1m: 0.75 },
      }),
      toGroupedSelectOption({
        id: 2,
        name: 'gpt-6.1-sol',
        model: 'gpt-6.1-sol',
        group_key: 'grp-15',
        group_name: 'ChatGPT 对话 · 官方直转高稳',
        group_multiplier: 0.33,
        pricing: { type: 'text', input_price_per_1m: 0.66, output_price_per_1m: 3.3 },
      }),
    ]
    const wrapper = mount(AppSelect, {
      attachTo: document.body,
      props: { modelValue: '1', options, ariaLabel: '助手模型', searchable: true },
      global: { components: { AppButton } },
    })
    await wrapper.get('button').trigger('click')
    await flushPromises()

    const menu = document.querySelector<HTMLElement>('[role="listbox"][aria-label="助手模型"]')!
    expect(menu.style.width).toBe('460px')
    expect(wrapper.get('button').text()).toBe('gpt-6.1-sol')

    const pills = document.querySelectorAll<HTMLButtonElement>('.app-select__group-pill')
    expect(pills.length).toBe(3) // 全部 + 2 groups
    expect(pills[1]!.textContent).toContain('0.075x')
    expect(pills[1]!.textContent).not.toContain('0.75折')
    expect(pills[2]!.textContent).toContain('0.33x')
    pills[2]!.click()
    await flushPromises()

    const visible = document.querySelectorAll('[role="listbox"][aria-label="助手模型"] [role="option"]')
    expect(visible).toHaveLength(1)
    expect(visible[0]!.textContent).toContain('0.33x 倍率')
    expect(visible[0]!.textContent).toContain('按Token')
    expect(visible[0]!.textContent).toContain('ChatGPT 对话 · 官方直转高稳')
    expect(visible[0]!.textContent).toContain('¥0.66')

    wrapper.unmount()
  })

  it('renders Sub2API-style multi-tier pricing, official benchmark comparison, and discount sorting', async () => {
    const options = [
      toGroupedSelectOption({
        id: 306,
        name: 'Seedream 5.0 Pro 官方生图',
        model: 'doubao-seedream-5-0-pro-260628',
        group_key: 'grp-31',
        group_name: 'Seedream 5.0 / 5.5 官方生图 · 按张（官方6折）',
        group_multiplier: 0.6,
        group_description: '• 5.0 Pro：1K / 1.5K ¥0.18/张 (官价¥0.30) ｜ 2K ¥0.36/张 (官价¥0.60)',
        is_default: true,
        pricing: { type: 'image', currency: 'CNY', prices: { '1K': 0.18, '1.5K': 0.18, '2K': 0.36 } },
      }),
      toGroupedSelectOption({
        id: 269,
        name: 'gpt-image-2.6',
        model: 'gpt-image-2.6',
        group_key: 'grp-23',
        group_name: 'GPT Image 2 / 2.5 / 2.6 生图 · 按张（官方1折）',
        group_multiplier: 0.1,
        group_description: '• 现价：1K / 2K ¥0.024/张 (官价¥0.24) ｜ 4K ¥0.048/张 (官价¥0.48)\n• 特性：支持文生图与多图参考编辑，前9张参考图免费',
        pricing: { type: 'image', currency: 'CNY', prices: { '1K': 0.024, '2K': 0.024, '4K': 0.048 } },
      }),
    ]
    const wrapper = mount(AppSelect, {
      attachTo: document.body,
      props: { modelValue: '306', options, ariaLabel: '生成模型', searchable: true, menuWidth: 236 },
      global: { components: { AppButton } },
    })
    await wrapper.get('button').trigger('click')
    await flushPromises()

    // Even when a caller passes a narrow trigger menuWidth (e.g. 236px on ShortDramaStoryboardPage), grouped menus stay at 460px
    const genMenu = document.querySelector<HTMLElement>('[role="listbox"][aria-label="生成模型"]')!
    expect(genMenu.style.width).toBe('460px')

    const initialRows = document.querySelectorAll('[role="listbox"][aria-label="生成模型"] [role="option"]')
    expect(initialRows).toHaveLength(2)
    // Raw internal slug should not clutter visible text
    expect(initialRows[0]!.textContent).not.toContain('doubao-seedream-5-0-pro-260628')
    expect(initialRows[0]!.textContent).toContain('官方6折')
    expect(initialRows[0]!.textContent).toContain('按张计费')
    expect(initialRows[0]!.textContent).toContain('1K/1.5K ¥0.18/张 (官价¥0.30) ｜ 2K ¥0.36/张 (官价¥0.60)')

    expect(initialRows[1]!.textContent).toContain('官方1折')
    expect(initialRows[1]!.textContent).toContain('1K/2K ¥0.024/张 (官价¥0.24) ｜ 4K ¥0.048/张 (官价¥0.48)')
    expect(initialRows[1]!.textContent).toContain('前9张参考图免费')

    // Click 折扣优先 -> gpt-image-2.6 (官方1折) moves above Seedream (官方6折)
    const sortBtn = document.querySelector<HTMLButtonElement>('.app-select__sort-toggle')!
    sortBtn.click()
    await flushPromises()

    const sortedRows = document.querySelectorAll('[role="listbox"][aria-label="生成模型"] [role="option"]')
    expect(sortedRows[0]!.textContent).toContain('gpt-image-2.6')
    expect(sortedRows[0]!.textContent).toContain('官方1折')
    expect(sortedRows[1]!.textContent).toContain('Seedream 5.0 Pro 官方生图')

    // Simulate horizontal overflow on .app-select__group-pills and verify left/right nav controls
    const pillsTrack = document.querySelector<HTMLElement>('.app-select__group-pills')!
    Object.defineProperty(pillsTrack, 'clientWidth', { configurable: true, value: 300 })
    Object.defineProperty(pillsTrack, 'scrollWidth', { configurable: true, value: 640 })
    pillsTrack.scrollLeft = 0
    pillsTrack.dispatchEvent(new Event('scroll'))
    await flushPromises()

    const prevBtn = document.querySelector<HTMLButtonElement>('.app-select__pills-nav--prev')!
    const nextBtn = document.querySelector<HTMLButtonElement>('.app-select__pills-nav--next')!
    expect(prevBtn).not.toBeNull()
    expect(nextBtn).not.toBeNull()
    expect(prevBtn.disabled).toBe(true)
    expect(nextBtn.disabled).toBe(false)

    nextBtn.click()
    await flushPromises()
    expect(pillsTrack.scrollLeft).toBeGreaterThan(0)
    expect(prevBtn.disabled).toBe(false)

    prevBtn.click()
    await flushPromises()
    expect(pillsTrack.scrollLeft).toBe(0)
    expect(prevBtn.disabled).toBe(true)

    wrapper.unmount()
  })



  it('sorts channel groups and models by group_multiplier ascending before group_id', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore(pinia)
    auth.$patch({
      enabled: true,
      deploymentRole: 'studio',
      user: { id: 1, username: 'admin', nickname: 'Admin', avatar_url: '', is_super_admin: true },
    })

    vi.spyOn(api, 'enums').mockResolvedValue({
      data: { ai_task_type: [{ value: 1, label: '对话' }], image_model_type: [], video_model_type: [] },
    } as never)
    vi.spyOn(api, 'generationCapabilities').mockResolvedValue({ data: { image: {}, video: {} } } as never)

    vi.spyOn(api, 'configs').mockResolvedValue({
      data: {
        items: [
          {
            id: 201,
            name: '高倍率老分组模型',
            model: 'high-rate-model',
            task_type: 1,
            task_types: [1],
            api_protocol: 'novelvids',
            is_active: true,
            is_default: false,
            concurrency: 2,
            group_id: 12,
            group_key: 'grp-12',
            group_name: '官方直转高稳',
            group_multiplier: 0.33,
          },
          {
            id: 202,
            name: '无倍率分组模型',
            model: 'no-rate-model',
            task_type: 1,
            task_types: [1],
            api_protocol: 'novelvids',
            is_active: true,
            is_default: false,
            concurrency: 2,
            group_id: 5,
            group_key: 'grp-5',
            group_name: '默认常规分组',
            group_multiplier: null,
          },
          {
            id: 203,
            name: '福利低倍率新分组模型',
            model: 'welfare-model',
            task_type: 1,
            task_types: [1],
            api_protocol: 'novelvids',
            is_active: true,
            is_default: false,
            concurrency: 2,
            group_id: 43,
            group_key: 'grp-43',
            group_name: '福利特惠分组',
            group_multiplier: 0.05,
          },
        ],
      },
    } as never)

    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/settings', component: ConfigPage }] })
    const wrapper = mount(ConfigPage, { global: { plugins: [pinia, router], components: { AppButton } } })
    await flushPromises()

    const navTexts = wrapper.findAll('.group-nav-item').map(btn => btn.text())
    expect(navTexts).toHaveLength(4) // 全部 + 3 groups
    expect(navTexts[1]).toContain('福利特惠分组')
    expect(navTexts[2]).toContain('官方直转高稳')
    expect(navTexts[3]).toContain('默认常规分组')

    const cardTexts = wrapper.findAll('.model-config-card').map(card => card.text())
    expect(cardTexts[0]).toContain('福利低倍率新分组模型')
    expect(cardTexts[1]).toContain('高倍率老分组模型')
    expect(cardTexts[2]).toContain('无倍率分组模型')

    wrapper.unmount()
  })
})
