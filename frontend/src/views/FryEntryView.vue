<template>
  <section class="page fry-entry-page" data-testid="fry-entry-view">
    <header class="page-head">
      <div>
        <h2>鱼苗入场按区核销</h2>
        <p class="page-desc">
          按检疫编号签发苗种入场回执，养殖区凭回执与点收单登记核销；撤销与改配冲突在此闭环。
        </p>
      </div>
      <div class="page-actions">
        <input v-model="cert" class="cert-input" data-testid="cert-input" placeholder="检疫编号，如 FRY-HN-20260825" />
        <button class="btn primary" data-testid="query-cert" type="button" :disabled="loading" @click="reload">
          {{ loading ? '加载中…' : '查询苗批' }}
        </button>
      </div>
    </header>

    <p v-if="notice" class="action-notice" :class="notice.ok ? 'ok' : 'bad'" data-testid="action-notice">
      {{ notice.text }}
    </p>

    <div v-if="snap" class="stat-row">
      <article class="stat-card"><span class="stat-label">原始苗批尾数</span><strong class="stat-value">{{ snap.batch.原始尾数 }}</strong></article>
      <article class="stat-card"><span class="stat-label">仍有效尾数</span><strong class="stat-value">{{ snap.batch.仍有效尾数 }}</strong></article>
      <article class="stat-card"><span class="stat-label">检疫撤销中</span><strong class="stat-value warn">{{ snap.batch.撤销中尾数 }}</strong></article>
      <article class="stat-card"><span class="stat-label">两区分配合计（净）</span><strong class="stat-value">{{ snap.batch.两区分配合计 }}</strong></article>
      <article class="stat-card"><span class="stat-label">已实际入场</span><strong class="stat-value good">{{ snap.batch.已入场尾数 }}</strong></article>
      <article class="stat-card"><span class="stat-label">批次入场状态</span><strong class="stat-value">
        <span class="badge" :class="badgeClass(snap.case.入场状态)">{{ snap.case.入场状态 }}</span>
      </strong></article>
    </div>

    <section v-if="zoneInfo && zoneInfo.ok" class="zone-panel" data-testid="zone-panel">
      <div class="zone-head">
        <h3>养殖区接收核查</h3>
        <div class="zone-query">
          <input v-model="zone" data-testid="zone-input" placeholder="养殖区，如 北区" />
          <button class="btn" type="button" @click="loadZone">查询该区</button>
        </div>
      </div>
      <div class="zone-metrics">
        <div><span>申请</span><b>{{ zoneInfo.申请尾数 }}</b></div>
        <div><span>入口已点收</span><b>{{ zoneInfo.已点收尾数 }}</b></div>
        <div><span>已核销入场</span><b class="good">{{ zoneInfo.已入场尾数 }}</b></div>
        <div><span>船上/未点收</span><b>{{ zoneInfo['船上/未点收尾数'] }}</b></div>
        <div><span>资格受阻</span><b class="warn">{{ zoneInfo.资格受阻尾数 }}</b></div>
        <div><span>已改配转出</span><b>{{ zoneInfo.已改配转出尾数 }}</b></div>
        <div class="headline"><span>当前还可接收</span><b :class="zoneInfo.还可接收尾数 > 0 ? 'good' : 'warn'">{{ zoneInfo.还可接收尾数 }}</b></div>
      </div>
      <p class="zone-desc">{{ zoneInfo.查询说明 }}</p>
      <div v-if="zoneInfo.短缺" class="shortage-box" :class="zoneInfo.短缺.处理方式.includes('已接手') ? 'resolved' : 'conflict'" data-testid="shortage-box">
        <b>短缺处理（{{ zoneInfo.短缺.处理方式 }}）：</b>{{ zoneInfo.短缺.说明 }}
      </div>
    </section>

    <nav class="tab-bar" data-testid="tabs">
      <button v-for="t in TABS" :key="t.key" class="tab" :class="{ active: tab === t.key }" type="button"
              :data-testid="`tab-${t.key}`" @click="tab = t.key">{{ t.label }}</button>
    </nav>

    <!-- 养殖区接收清单 -->
    <section v-if="tab === 'list'" class="tab-panel">
      <div class="table-scroll">
        <table class="data-table" data-testid="receiving-list-table">
          <thead><tr>
            <th>养殖区</th><th>回执编号</th><th>申请尾数</th><th>已点收</th><th>待核销</th>
            <th>已入场</th><th>已转出</th><th>待接收</th><th>回执结论</th><th>改配/入场说明</th>
          </tr></thead>
          <tbody>
            <tr v-for="row in snap?.receiving_list ?? []" :key="row.回执编号 + row.养殖区">
              <td>{{ row.养殖区 }}</td>
              <td class="code">{{ row.回执编号 }}</td>
              <td>{{ row.申请尾数 }}</td>
              <td>{{ row.已点收尾数 }}</td>
              <td>{{ row.待核销尾数 ?? 0 }}</td>
              <td class="good">{{ row.已核销入场尾数 }}</td>
              <td>{{ row.已改配转出尾数 }}</td>
              <td>{{ row.待接收尾数 }}</td>
              <td><span class="badge" :class="badgeClass(row.回执结论)">{{ row.回执结论 }}</span></td>
              <td class="muted">
                <span v-if="row.改配通知.length">改配：{{ row.改配通知.map(n => `${n.改配编号}→${n.接收养殖区}(${n.状态})`).join('；') }}<br /></span>
                入场记录 {{ row.入场记录.length }} 条
                <span v-for="l in row.入场记录" :key="l.台账编号" class="ledger-line">
                  {{ l.尾数 }}尾@{{ l.点收时间 }}/{{ l.地点 }}
                </span>
              </td>
            </tr>
            <tr v-if="!snap || !snap.receiving_list.length"><td colspan="10" class="empty-state">暂无接收清单</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 回执 -->
    <section v-else-if="tab === 'receipts'" class="tab-panel">
      <form class="work-form" data-testid="apply-form" @submit.prevent="submitApply">
        <h4>办理鱼苗入场 · 按检疫编号签发回执</h4>
        <label><span>接收养殖区</span><input v-model="applyForm.养殖区" data-testid="apply-zone" placeholder="北区" /></label>
        <label><span>申请尾数</span><input v-model="applyForm.申请尾数" data-testid="apply-qty" inputmode="numeric" placeholder="5000" /></label>
        <label><span>原始尾数（新批必填）</span><input v-model="applyForm.原始尾数" placeholder="8000" /></label>
        <label><span>鱼苗品种</span><input v-model="applyForm.鱼苗品种" /></label>
        <label><span>来源苗场</span><input v-model="applyForm.来源苗场" /></label>
        <label><span>到港地点</span><input v-model="applyForm.到港地点" /></label>
        <button class="btn primary" type="submit" :disabled="busy === 'apply'">{{ busy === 'apply' ? '办理中…' : '签发苗种入场回执' }}</button>
      </form>
      <div class="table-scroll">
        <table class="data-table" data-testid="receipts-table">
          <thead><tr><th>回执编号</th><th>养殖区（原区）</th><th>申请编号</th><th>签发尾数</th><th>已入场</th><th>已转出</th><th>状态</th><th>说明</th></tr></thead>
          <tbody>
            <tr v-for="r in snap?.receipts ?? []" :key="String(r.id)">
              <td class="code">{{ r.回执编号 }}</td><td>{{ r.养殖区 }}</td><td class="code">{{ r.申请编号 }}</td>
              <td>{{ r.签发尾数 }}</td><td class="good">{{ r.已入场尾数 }}</td><td>{{ r.已转出尾数 }}</td>
              <td><span class="badge" :class="badgeClass(r.回执状态)">{{ r.回执状态 }}</span></td>
              <td class="muted">{{ r.状态说明 }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 点收单补交 -->
    <section v-else-if="tab === 'tally'" class="tab-panel">
      <form class="work-form" data-testid="tally-form" @submit.prevent="submitTally">
        <h4>接收台点收单补交（离线计数终端，须含地点与时间，关联原申请）</h4>
        <label><span>原申请编号</span><input v-model="tallyForm.申请编号" data-testid="tally-app" /></label>
        <label><span>回执编号（可选）</span><input v-model="tallyForm.回执编号" /></label>
        <label><span>点收尾数</span><input v-model="tallyForm.点收尾数" data-testid="tally-qty" inputmode="numeric" /></label>
        <label><span>点收地点</span><input v-model="tallyForm.地点" data-testid="tally-location" /></label>
        <label><span>点收时间</span><input v-model="tallyForm.点收时间" data-testid="tally-time" placeholder="YYYY-MM-DD HH:MM:SS" /></label>
        <label><span>终端编号</span><input v-model="tallyForm.终端编号" /></label>
        <label><span>终端流水号（幂等）</span><input v-model="tallyForm.终端流水号" /></label>
        <label><span>点收员</span><input v-model="tallyForm.点收员" /></label>
        <button class="btn primary" type="submit" :disabled="busy === 'tally'">{{ busy === 'tally' ? '上传中…' : '补交上传点收单' }}</button>
      </form>
      <div class="table-scroll">
        <table class="data-table" data-testid="tally-table">
          <thead><tr><th>点收单号</th><th>终端流水号</th><th>养殖区</th><th>尾数</th><th>已核销</th><th>地点</th><th>点收时间</th><th>终端</th><th>上传状态</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="t in snap?.tally_slips ?? []" :key="String(t.id)">
              <td class="code">{{ t.点收单号 }}</td><td class="code">{{ t.终端流水号 || '—' }}</td>
              <td>{{ t.养殖区 }}</td><td>{{ t.点收尾数 }}</td><td>{{ t.已核销尾数 }}</td>
              <td>{{ t.地点 }}</td><td>{{ t.点收时间 }}</td><td>{{ t.终端编号 || '—' }}</td>
              <td><span class="badge" :class="t.上传状态 === '已上传' ? 'green' : 'amber'">{{ t.上传状态 ?? t.status }}</span></td>
              <td><button class="link" type="button" :data-testid="`quick-writeoff-${t.点收单号}`" @click="quickWriteOff(t)">凭单登记核销</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 登记核销 -->
    <section v-else-if="tab === 'writeoff'" class="tab-panel">
      <form class="work-form" data-testid="writeoff-form" @submit.prevent="submitWriteOff">
        <h4>养殖区登记核销（凭苗种入场回执确认实际入场）</h4>
        <label><span>点收单编号</span><input v-model="writeoffForm.点收单编号" data-testid="wo-tally" /></label>
        <label><span>回执编号（无点收单时）</span><input v-model="writeoffForm.回执编号" /></label>
        <label><span>核销尾数（留空按点收单未核数）</span><input v-model="writeoffForm.尾数" inputmode="numeric" /></label>
        <label><span>登记养殖区（须与回执原区一致）</span><input v-model="writeoffForm.养殖区" /></label>
        <label><span>登记员</span><input v-model="writeoffForm.登记员" /></label>
        <button class="btn primary" type="submit" :disabled="busy === 'writeoff'">{{ busy === 'writeoff' ? '核销中…' : '确认登记入场' }}</button>
      </form>
      <div class="hint-box">核销成功后生成只追加的入场台账，按原养殖区与原点收时间留档；检疫撤销后也不得改区改写。</div>
      <div class="table-scroll">
        <table class="data-table" data-testid="ledger-table">
          <thead><tr><th>台账编号</th><th>养殖区（原区）</th><th>回执</th><th>点收单</th><th>尾数</th><th>点收时间</th><th>地点</th><th>登记员</th></tr></thead>
          <tbody>
            <tr v-for="l in snap?.ledger ?? []" :key="String(l.id)">
              <td class="code">{{ l.台账编号 }}</td><td><b>{{ l.养殖区 }}</b></td><td class="code">{{ l.回执编号 }}</td>
              <td class="code">{{ l.点收单号 || '—' }}</td><td>{{ l.尾数 }}</td><td>{{ l.点收时间 }}</td>
              <td>{{ l.地点 || '—' }}</td><td>{{ l.登记员 || '—' }}</td>
            </tr>
            <tr v-if="!snap || !snap.ledger.length"><td colspan="8" class="empty-state">尚未登记实际入场</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 检疫撤销 -->
    <section v-else-if="tab === 'revoke'" class="tab-panel">
      <form class="work-form" data-testid="revoke-form" @submit.prevent="submitRevocation">
        <h4>登记苗场部分检疫撤销（可用数量按原始苗批核减）</h4>
        <label><span>撤销尾数</span><input v-model="revokeForm.撤销尾数" data-testid="revoke-qty" inputmode="numeric" /></label>
        <label class="wide"><span>撤销原因</span><input v-model="revokeForm.撤销原因" /></label>
        <label><span>签发机构</span><input v-model="revokeForm.签发机构" /></label>
        <label><span>操作人</span><input v-model="revokeForm.操作人" /></label>
        <label><span>撤销时间（留空取当前）</span><input v-model="revokeForm.撤销时间" placeholder="YYYY-MM-DD HH:MM:SS" /></label>
        <button class="btn primary danger-btn" type="submit" :disabled="busy === 'revoke'">{{ busy === 'revoke' ? '提交中…' : '登记检疫撤销' }}</button>
      </form>
      <div class="table-scroll">
        <table class="data-table" data-testid="revocations-table">
          <thead><tr><th>撤销编号</th><th>撤销尾数</th><th>原因</th><th>机构/操作人</th><th>撤销时间</th><th>状态</th><th>结束时间</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="r in snap?.revocations ?? []" :key="String(r.id)">
              <td class="code">{{ r.撤销编号 }}</td><td>{{ r.撤销尾数 }}</td><td class="muted">{{ r.撤销原因 }}</td>
              <td>{{ r.签发机构 }}<br />{{ r.操作人 }}</td><td>{{ r.撤销时间 }}</td>
              <td><span class="badge" :class="r.状态 === '生效中' ? 'red' : 'green'">{{ r.状态 }}</span></td>
              <td>{{ r.结束时间 || '—' }}</td>
              <td><button v-if="r.状态 === '生效中'" class="link" type="button"
                         :data-testid="`resume-${r.撤销编号}`" @click="resumeRevocation(r)">撤销结束 · 恢复核查</button>
                  <span v-else class="muted">{{ r.恢复说明 }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 改配通知 -->
    <section v-else-if="tab === 'realloc'" class="tab-panel">
      <form class="work-form" data-testid="realloc-form" @submit.prevent="submitReallocation">
        <h4>开具改配通知（未接收份额交由另一养殖区接收员接手）</h4>
        <label><span>源申请编号</span><input v-model="reallocForm.源申请编号" data-testid="real-src" /></label>
        <label><span>改配尾数</span><input v-model="reallocForm.改配尾数" data-testid="real-qty" inputmode="numeric" /></label>
        <label><span>接收养殖区</span><input v-model="reallocForm.接收养殖区" data-testid="real-zone" placeholder="南区" /></label>
        <label><span>接收员</span><input v-model="reallocForm.接收员" /></label>
        <label class="wide"><span>改配原因</span><input v-model="reallocForm.原因" /></label>
        <button class="btn primary" type="submit" :disabled="busy === 'realloc'">{{ busy === 'realloc' ? '开具中…' : '开具改配通知' }}</button>
      </form>
      <div class="hint-box">资格已被检疫撤销的等待份额不能通过改配/换区取得入场许可；系统会拦截，须先结束撤销恢复核查。</div>
      <div class="table-scroll">
        <table class="data-table" data-testid="realloc-table">
          <thead><tr><th>改配编号</th><th>源区→接收区</th><th>尾数</th><th>接收员</th><th>通知时间</th><th>状态</th><th>新回执</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="n in snap?.reallocations ?? []" :key="String(n.id)">
              <td class="code">{{ n.改配编号 }}</td>
              <td>{{ n.源养殖区 }} → <b>{{ n.接收养殖区 }}</b></td><td>{{ n.改配尾数 }}</td>
              <td>{{ n.接收员 || '—' }}</td><td>{{ n.通知时间 }}</td>
              <td><span class="badge" :class="n.状态 === '待接手' ? 'amber' : n.状态 === '已接手' ? 'green' : 'gray'">{{ n.状态 }}</span></td>
              <td class="code">{{ n.新回执编号 || '—' }}</td>
              <td><button v-if="n.状态 === '待接手'" class="link" type="button"
                          :data-testid="`accept-${n.改配编号}`" @click="acceptReallocation(n)">接收员接手</button>
                  <span v-else class="muted">已闭环</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <footer class="page-foot">
      <span>数据按检疫编号 {{ cert }} 实时核算 · 后端 /api/fry-entry</span>
      <span v-if="loading" class="muted">刷新中…</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { fryEntryApi, type ActionResp, type BatchSnapshot, type ZoneStatus } from '@/api/fry-entry'

const TABS = [
  { key: 'list', label: '养殖区接收清单' },
  { key: 'receipts', label: '苗种入场回执' },
  { key: 'tally', label: '点收单补交' },
  { key: 'writeoff', label: '登记核销 / 台账' },
  { key: 'revoke', label: '检疫撤销' },
  { key: 'realloc', label: '改配通知' },
] as const

type TabKey = (typeof TABS)[number]['key']

const cert = ref('FRY-HN-20260825')
const zone = ref('北区')
const tab = ref<TabKey>('list')
const snap = ref<BatchSnapshot | null>(null)
const zoneInfo = ref<ZoneStatus | null>(null)
const loading = ref(false)
const busy = ref('')
const notice = ref<{ ok: boolean; text: string } | null>(null)

const applyForm = ref({ 养殖区: '北区', 申请尾数: '5000', 原始尾数: '8000', 鱼苗品种: '石斑鱼', 来源苗场: '海南热带苗场', 到港地点: '北港码头' })
const tallyForm = ref({
  申请编号: 'APP-HN-20260825-NB', 回执编号: '', 点收尾数: '3000',
  地点: '北港码头北区入口点收台（3号计数口）', 点收时间: '2026-12-05 09:12:00',
  终端编号: 'OFFLINE-COUNT-07', 终端流水号: 'OC07-20261205-0912', 点收员: '韩立',
})
const writeoffForm = ref({ 点收单编号: 'TALLY-HN-20260825-NB-01', 回执编号: '', 尾数: '', 养殖区: '', 登记员: '北区登记员·周砚' })
const revokeForm = ref({ 撤销尾数: '2000', 撤销原因: '船上待检段检疫复核异常，部分撤销检疫合格证明', 签发机构: '海南热带苗场检疫室 / 北港检疫站', 操作人: '检疫员·许岚', 撤销时间: '2026-12-05 13:40:00' })
const reallocForm = ref({ 源申请编号: 'APP-HN-20260825-NB', 改配尾数: '2000', 接收养殖区: '南区', 接收员: '林晚', 原因: '北区船上未接收份额改由南区接手' })

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : '操作失败'
}

function badgeClass(status: unknown): string {
  const s = String(status ?? '')
  if (s === '已入场' || s === '已结束' || s === '已接手' || s === '已上传') return 'green'
  if (s === '待改配' || s === '生效中') return 'red'
  if (s === '获准接收' || s === '待接手' || s === '终端待上传' || s === '待确认') return 'amber'
  return 'gray'
}

async function loadZone() {
  const c = cert.value.trim()
  const z = zone.value.trim()
  if (!c || !z) return
  try {
    zoneInfo.value = await fryEntryApi.zoneStatus(c, z)
  } catch (e) {
    notice.value = { ok: false, text: errMsg(e) }
  }
}

async function reload() {
  const c = cert.value.trim()
  if (!c) {
    notice.value = { ok: false, text: '请输入检疫编号' }
    return
  }
  loading.value = true
  notice.value = null
  try {
    snap.value = await fryEntryApi.snapshot(c)
    if (!snap.value.ok) notice.value = { ok: false, text: snap.value.message || '未找到该检疫编号的入场案件' }
    await loadZone()
  } catch (e) {
    notice.value = { ok: false, text: errMsg(e) }
  } finally {
    loading.value = false
  }
}

async function runAction(key: string, fn: () => Promise<ActionResp>) {
  busy.value = key
  notice.value = null
  try {
    const res = await fn()
    notice.value = { ok: res.ok, text: res.message }
    if (res.ok) await reload()
  } catch (e) {
    notice.value = { ok: false, text: errMsg(e) }
  } finally {
    busy.value = ''
  }
}

const num = (v: string): number | undefined => {
  const n = Number(v)
  return Number.isFinite(n) && v.trim() !== '' ? n : undefined
}

function submitApply() {
  void runAction('apply', () => fryEntryApi.apply({
    检疫编号: cert.value.trim(),
    养殖区: applyForm.value.养殖区.trim(),
    申请尾数: num(applyForm.value.申请尾数),
    原始尾数: num(applyForm.value.原始尾数),
    鱼苗品种: applyForm.value.鱼苗品种,
    来源苗场: applyForm.value.来源苗场,
    到港地点: applyForm.value.到港地点,
  }))
}

function submitTally() {
  void runAction('tally', () => fryEntryApi.submitTally({
    申请编号: tallyForm.value.申请编号.trim() || undefined,
    回执编号: tallyForm.value.回执编号.trim() || undefined,
    点收尾数: num(tallyForm.value.点收尾数),
    地点: tallyForm.value.地点.trim(),
    点收时间: tallyForm.value.点收时间.trim(),
    终端编号: tallyForm.value.终端编号.trim(),
    终端流水号: tallyForm.value.终端流水号.trim(),
    点收员: tallyForm.value.点收员.trim(),
  }))
}

function submitWriteOff() {
  void runAction('writeoff', () => fryEntryApi.writeOff({
    点收单编号: writeoffForm.value.点收单编号.trim() || undefined,
    回执编号: writeoffForm.value.回执编号.trim() || undefined,
    尾数: num(writeoffForm.value.尾数),
    养殖区: writeoffForm.value.养殖区.trim() || undefined,
    登记员: writeoffForm.value.登记员.trim(),
  }))
}

function quickWriteOff(t: Record<string, unknown>) {
  void runAction('writeoff', () => fryEntryApi.writeOff({
    点收单编号: String(t.点收单号), 登记员: '接收台',
  }))
}

function submitRevocation() {
  void runAction('revoke', () => fryEntryApi.createRevocation({
    检疫编号: cert.value.trim(),
    撤销尾数: num(revokeForm.value.撤销尾数),
    撤销原因: revokeForm.value.撤销原因,
    签发机构: revokeForm.value.签发机构,
    操作人: revokeForm.value.操作人,
    撤销时间: revokeForm.value.撤销时间.trim() || undefined,
  }))
}

function resumeRevocation(r: Record<string, unknown>) {
  void runAction('revoke', () => fryEntryApi.resumeRevocation(String(r.撤销编号), { 操作人: '接收台' }))
}

function submitReallocation() {
  void runAction('realloc', () => fryEntryApi.createReallocation({
    源申请编号: reallocForm.value.源申请编号.trim(),
    改配尾数: num(reallocForm.value.改配尾数),
    接收养殖区: reallocForm.value.接收养殖区.trim(),
    接收员: reallocForm.value.接收员.trim(),
    原因: reallocForm.value.原因,
  }))
}

function acceptReallocation(n: Record<string, unknown>) {
  void runAction('realloc', () => fryEntryApi.acceptReallocation(String(n.改配编号), { 接收员: String(n.接收员 || '接收员') }))
}

onMounted(reload)
</script>

<style scoped>
.fry-entry-page { --brand: #1f6feb; }
.cert-input { min-width: 280px; padding: 7px 10px; border: 1px solid var(--border, #d0d5dd); border-radius: 6px; font-size: 13px; }
.page-actions { display: flex; gap: 8px; align-items: center; }
.action-notice { padding: 9px 12px; border-radius: 8px; font-size: 13px; margin: 8px 0; border: 1px solid transparent; }
.action-notice.ok { background: #ecfdf3; color: #027a48; border-color: #abefc6; }
.action-notice.bad { background: #fef3f2; color: #b42318; border-color: #fecdca; }
.stat-value.warn { color: #b54708; }
.stat-value.good, .good { color: #027a48; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; white-space: nowrap; background: #f2f4f7; color: #475467; }
.badge.green { background: #ecfdf3; color: #027a48; }
.badge.red { background: #fef3f2; color: #b42318; }
.badge.amber { background: #fffaeb; color: #b54708; }
.badge.gray { background: #f2f4f7; color: #475467; }
.zone-panel { background: #fff; border: 1px solid var(--border, #e4e7ec); border-radius: 10px; padding: 12px 14px; margin: 10px 0 14px; }
.zone-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.zone-head h3 { margin: 0; font-size: 15px; }
.zone-query { display: flex; gap: 6px; }
.zone-query input { padding: 6px 10px; border: 1px solid var(--border, #d0d5dd); border-radius: 6px; font-size: 13px; }
.zone-metrics { display: flex; flex-wrap: wrap; gap: 18px; margin: 10px 0 6px; }
.zone-metrics div { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: var(--muted, #667085); }
.zone-metrics b { font-size: 18px; color: #101828; }
.zone-metrics .headline b { font-size: 22px; }
.zone-desc { font-size: 12.5px; color: #475467; margin: 4px 0 8px; }
.shortage-box { border-radius: 8px; padding: 9px 12px; font-size: 13px; line-height: 1.6; }
.shortage-box.conflict { background: #fffaeb; border: 1px solid #fedf89; color: #7a2e0e; }
.shortage-box.resolved { background: #ecfdf3; border: 1px solid #abefc6; color: #027a48; }
.tab-bar { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 12px; border-bottom: 1px solid var(--border, #e4e7ec); }
.tab { border: none; background: transparent; padding: 8px 14px; font-size: 13.5px; color: #475467; cursor: pointer; border-bottom: 2px solid transparent; }
.tab.active { color: var(--brand, #1f6feb); border-bottom-color: var(--brand, #1f6feb); font-weight: 600; }
.tab-panel { margin-bottom: 20px; }
.work-form { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: flex-end; background: #fff; border: 1px solid var(--border, #e4e7ec); border-radius: 10px; padding: 14px; margin-bottom: 14px; }
.work-form h4 { width: 100%; margin: 0 0 2px; font-size: 14px; }
.work-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted, #667085); }
.work-form label.wide { flex: 1 1 320px; }
.work-form input { min-width: 150px; padding: 7px 10px; border: 1px solid var(--border, #d0d5dd); border-radius: 6px; font-size: 13px; }
.work-form .btn { margin-bottom: 1px; }
.danger-btn { background: #b42318; border-color: #b42318; }
.hint-box { background: #eff8ff; border: 1px solid #b2ddff; color: #175cd3; border-radius: 8px; padding: 9px 12px; font-size: 12.5px; margin-bottom: 12px; }
.code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; white-space: nowrap; }
.muted { color: var(--muted, #667085); font-size: 12px; }
.ledger-line { display: block; color: #475467; }
</style>
