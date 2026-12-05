import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import JobTimelineView from '@/views/JobTimelineView.vue'
import DagGraphView from '@/views/DagGraphView.vue'
import FryEntryView from '@/views/FryEntryView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 鱼苗入场按区核销专用工作台（须在通用 /:moduleKey 之前）
    { path: '/fry_entry', name: 'fry_entry', component: FryEntryView },
    // 特殊视图：job-timeline
    { path: '/harvest', name: 'harvest', component: JobTimelineView, props: { moduleKey: 'harvest' } },
    { path: '/disease_ctrl', name: 'disease_ctrl', component: JobTimelineView, props: { moduleKey: 'disease_ctrl' } },
    // 特殊视图：dag-graph
    { path: '/trace_link', name: 'trace_link', component: DagGraphView, props: { moduleKey: 'trace_link' } },
    // 通用 CRUD 表格
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router