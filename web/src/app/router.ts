import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/modules/auth/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('@/modules/auth/RegisterView.vue'),
      meta: { public: true, title: '注册' },
    },
    {
      path: '/',
      component: () => import('@/components/AppShell.vue'),
      children: [
        {
          path: '',
          redirect: { name: 'dashboard' },
        },
        {
          // 兼容旧引用：保留具名路由，但不再提供/渲染 Agent 首页
          path: 'assistant-home',
          name: 'assistant',
          redirect: { name: 'dashboard' },
        },
        {
          path: 'dashboard',
          name: 'dashboard',
          component: () => import('@/modules/dashboard/DashboardView.vue'),
          meta: { title: '工作台' },
        },
        {
          path: 'roadmap',
          name: 'roadmap',
          component: () => import('@/modules/roadmap/RoadmapView.vue'),
          meta: { title: 'Java + AI 学习路线' },
        },
        {
          path: 'roadmap/stages/:id',
          name: 'roadmap-stage',
          component: () => import('@/modules/roadmap/StageView.vue'),
          meta: { title: '路线阶段' },
        },
        {
          path: 'roadmap/modules/:id',
          name: 'roadmap-module',
          component: () => import('@/modules/roadmap/ModuleView.vue'),
          meta: { title: '路线模块' },
        },
        {
          path: 'roadmap/nodes/:id',
          name: 'roadmap-node',
          component: () => import('@/modules/roadmap/NodeView.vue'),
          meta: { title: '知识节点' },
        },
        {
          path: 'goals',
          name: 'goals',
          component: () => import('@/modules/learning/GoalsView.vue'),
          meta: { title: '学习目标' },
        },
        {
          path: 'courses',
          name: 'courses',
          redirect: { name: 'roadmap' },
          meta: { title: '课程学习', legacy: true },
        },
        {
          path: 'courses/:slug',
          name: 'course-detail',
          redirect: { name: 'roadmap' },
          meta: { title: '课程路线', legacy: true },
        },
        {
          path: 'lessons/:lessonId',
          name: 'lesson',
          redirect: { name: 'roadmap' },
          meta: { title: '课时学习', legacy: true },
        },
        {
          path: 'plans',
          name: 'plans',
          component: () => import('@/modules/learning/PlansView.vue'),
          meta: { title: '学习计划' },
        },
        {
          path: 'plans/:id',
          name: 'plan-detail',
          component: () => import('@/modules/learning/PlanDetailView.vue'),
          meta: { title: '计划详情' },
        },
        {
          path: 'today',
          name: 'today',
          component: () => import('@/modules/learning/TodayView.vue'),
          meta: { title: '今日任务' },
        },
        {
          path: 'materials',
          name: 'materials',
          component: () => import('@/modules/materials/MaterialsView.vue'),
          meta: { title: '学习资料' },
        },
        {
          path: 'materials/:id',
          name: 'material-detail',
          component: () => import('@/modules/materials/MaterialDetailView.vue'),
          meta: { title: '资料详情' },
        },
        {
          path: 'quizzes/:id',
          name: 'quiz',
          component: () => import('@/modules/assessment/QuizView.vue'),
          meta: { title: '测验作答' },
        },
        {
          path: 'attempts/:id',
          name: 'attempt',
          component: () => import('@/modules/assessment/AttemptView.vue'),
          meta: { title: '测验结果' },
        },
        {
          path: 'wrong-questions',
          name: 'wrong-questions',
          component: () => import('@/modules/assessment/WrongQuestionsView.vue'),
          meta: { title: '错题集' },
        },
        {
          path: 'mastery',
          name: 'mastery',
          component: () => import('@/modules/assessment/MasteryView.vue'),
          meta: { title: '掌握度' },
        },
        {
          // 兼容旧引用：保留具名路由，但不再提供/渲染旧版知识问答页面
          path: 'knowledge',
          name: 'knowledge',
          redirect: { name: 'dashboard' },
        },
        {
          // 兼容旧引用：保留具名路由，但不再提供/渲染旧版对话生成计划页面
          path: 'agent/plan',
          name: 'agent-plan',
          redirect: { name: 'dashboard' },
        },
        {
          // 兼容旧引用：保留具名路由，但不再提供/渲染旧版任务 Agent 页面
          path: 'agent/tasks',
          name: 'agent-tasks',
          redirect: { name: 'dashboard' },
        },
        {
          path: 'activity',
          name: 'activity',
          component: () => import('@/modules/agent/ActivityView.vue'),
          meta: { title: '执行与审计' },
        },
        {
          path: 'assistant/health',
          name: 'assistant-health',
          component: () => import('@/modules/assistant/AssistantHealthView.vue'),
          meta: { title: '运行健康' },
        },
        {
          path: 'notifications',
          name: 'notifications',
          component: () => import('@/modules/notifications/NotificationsView.vue'),
          meta: { title: '通知' },
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/modules/settings/UnifiedSettingsView.vue'),
          meta: { title: '设置' },
        },
        {
          // 兼容旧入口：保留具名路由，但重定向到统一 /settings 的 AI 分区
          path: 'settings/ai',
          name: 'settings-ai',
          redirect: { name: 'settings', query: { section: 'ai' } },
        },
        {
          path: 'workspaces',
          name: 'workspace-artifacts',
          component: () => import('@/modules/roadmap/WorkspaceArtifactsView.vue'),
          meta: { title: '工作区与成果' },
        },
      ],
    },
    {
      path: '/admin',
      component: () => import('@/modules/admin/AdminShell.vue'),
      meta: { requiresAdmin: true },
      children: [
        { path: '', redirect: { name: 'admin-ai-models' } },
        {
          path: 'ai-models', name: 'admin-ai-models',
          component: () => import('@/modules/admin/AdminAiModelsView.vue'),
          meta: { title: '默认 AI 模型' },
        },
        {
          path: 'users', name: 'admin-users',
          component: () => import('@/modules/admin/AdminUsersView.vue'),
          meta: { title: '用户管理' },
        },
        {
          path: 'roadmaps', name: 'admin-roadmaps',
          component: () => import('@/modules/admin/AdminRoadmapsView.vue'),
          meta: { title: '学习路线与资源' },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/modules/NotFoundView.vue'),
      meta: { public: true, title: '页面不存在' },
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  // 首次导航前先用 /api/auth/me 恢复会话，不能只信本地缓存
  if (!auth.restored) await auth.restore()

  if (!to.meta.public && !auth.isAuthenticated) {
    return { name: 'login', query: to.fullPath !== '/' ? { redirect: to.fullPath } : {} }
  }
  if (to.meta.requiresAdmin && auth.user?.role !== 'ADMIN') return { name: 'dashboard' }
  if (to.meta.public && auth.isAuthenticated && (to.name === 'login' || to.name === 'register')) {
    return { name: 'dashboard' }
  }
  return true
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · StudyPilot` : 'StudyPilot'
})

export default router
