import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import QuizView from './QuizView.vue'
import AttemptView from './AttemptView.vue'
import { assessmentApi } from '@/services/current/assessment'
import { formatQuestionMarkdown, renderQuestionMarkdown } from '@/utils/questionMarkdown'

vi.mock('@/services/current/assessment', () => ({
  assessmentApi: {
    getQuiz: vi.fn(),
    submitAttempt: vi.fn(),
    getAttempt: vi.fn(),
    selfAssess: vi.fn(),
  },
}))

describe('QuizView IDEA-style coding editor', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('supports Tab indent, Shift+Tab outdent, Enter auto-indent, and disables browser spellcheck', async () => {
    vi.mocked(assessmentApi.getQuiz).mockResolvedValue({
      id: 'quiz-1',
      title: 'Java 入门测验',
      modelName: 'group/mix-plus',
      materialId: null,
      taskId: null,
      lessonId: null,
      questions: [
        {
          id: 'q-code',
          type: 'CODING',
          difficulty: 'EASY',
          codingKind: 'CODE_COMPLETION',
          language: 'JAVA',
          knowledgePoint: 'Java 入口与语法',
          questionText: '补全 main 方法',
          options: [],
          starterCode: 'public class Demo {\n}',
          sources: [],
        },
      ],
    })

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/quizzes/:id', component: QuizView }],
    })
    await router.push('/quizzes/quiz-1')
    await router.isReady()

    const wrapper = mount(QuizView, {
      global: { plugins: [createPinia(), router] },
    })
    await flushPromises()

    const textarea = wrapper.get('textarea.code-input')
    expect(textarea.attributes('spellcheck')).toBe('false')

    const el = textarea.element as HTMLTextAreaElement
    el.value = 'public class Demo {\n}'
    // Place cursor between '{' and '\n}' -> test Enter after '{'
    el.setSelectionRange(19, 19)
    await textarea.trigger('keydown', { key: 'Enter' })
    expect(el.value).toBe('public class Demo {\n    \n}')

    // Press Tab at line start -> inserts 4 spaces
    el.value = 'System.out.println();'
    el.setSelectionRange(0, 0)
    await textarea.trigger('keydown', { key: 'Tab' })
    expect(el.value).toBe('    System.out.println();')

    // Press Shift+Tab -> outdents 4 spaces
    el.setSelectionRange(4, 4)
    await textarea.trigger('keydown', { key: 'Tab', shiftKey: true })
    expect(el.value).toBe('System.out.println();')
  })
})

describe('AttemptView humanized evaluation and self-assess redirect', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('renders structured AI evaluation card instead of raw JSON and redirects to /roadmap after self-assess', async () => {
    vi.mocked(assessmentApi.getAttempt).mockResolvedValue({
      id: 'attempt-1',
      quizId: 'quiz-1',
      score: 97,
      status: 'GRADED',
      warning: null,
      reviewProgress: null,
      results: [
        {
          questionId: 'q-1',
          type: 'CODING',
          questionText: '修复关键字变量名与未闭合注释',
          knowledgePoint: '关键字规范与注释写法',
          correct: true,
          score: 97,
          evaluationMethod: 'AI_RUBRIC',
          codeAnswer: 'String class_Name = "LearnWeekly";',
          referenceAnswer: 'String planName = "LearnWeekly";',
          explanation: '变量名不能使用保留关键字。',
          evaluation: {
            questionId: 'q-1',
            score: 97,
            correctness: 40,
            completeness: 25,
            edgeCases: 20,
            clarityEfficiency: 12,
            issues: ['建议使用 camelCase 风格命名变量。'],
            feedback: '答案正确修复了关键字变量名与注释问题。',
            suggestedCode: 'public class StudyPlan {\n    public static void main(String[] args) {}\n}',
          },
        },
      ],
    } as never)
    vi.mocked(assessmentApi.selfAssess).mockResolvedValue({} as never)

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/attempts/:id', component: AttemptView },
        { path: '/roadmap', name: 'roadmap', component: { template: '<div>roadmap</div>' } },
      ],
    })
    await router.push('/attempts/attempt-1')
    await router.isReady()

    const wrapper = mount(AttemptView, {
      global: { plugins: [createPinia(), router] },
    })
    await flushPromises()

    const card = wrapper.get('[data-testid="ai-evaluation-card"]')
    expect(card.text()).toContain('正确性')
    expect(card.text()).toContain('40 / 40')
    expect(card.text()).toContain('总体评价')
    expect(card.text()).toContain('答案正确修复了关键字变量名与注释问题。')
    expect(card.text()).toContain('改进建议')
    expect(card.text()).toContain('建议使用 camelCase 风格命名变量。')
    expect(card.text()).toContain('参考优化代码')
    expect(card.text()).not.toContain('"questionId"')

    const scoreInput = wrapper.get('input.score-input')
    await scoreInput.setValue('85')
    await wrapper.findAll('button').find((b) => b.text().includes('提交自评'))!.trigger('click')
    await flushPromises()

    expect(assessmentApi.selfAssess).toHaveBeenCalledWith('attempt-1', {
      ratings: [{ knowledgePoint: '关键字规范与注释写法', score: 85 }],
    })
    expect(router.currentRoute.value.path).toBe('/roadmap')
  })

  it('formats embedded Java code, compiler errors, inline commands, and evaluation method labels in AttemptView', async () => {
    const sampleQuestion =
      '你从同学处拿到一个文件 CarRental.java，内容为： public class RentalQuote { public static void main(String[] args) { System.out.println("quote ok"); } } 执行 `javac CarRental.java` 时编译器报错： class RentalQuote is public, should be declared in a file named RentalQuote.java 要让它成功编译，最合适的做法是哪一项？'
    const studyPlanQuestion =
      'AI 编程插件为你生成了下面的类：\npublic class StudyPlan {\n    public static void main(String[] args) {\n        String class = "LearnWeekly";\n        /* 这一行尾注写成了块注释开头却没有闭合，属于非法注释\n        System.out.println(____);\n    }\n}'

    const formatted = formatQuestionMarkdown(sampleQuestion)
    expect(formatted).toContain('```java\npublic class RentalQuote {')
    expect(formatted).toContain('    public static void main(String[] args) {')
    expect(formatted).toContain('```text\nclass RentalQuote is public, should be declared in a file named RentalQuote.java\n```')

    const renderedStudyPlan = renderQuestionMarkdown(studyPlanQuestion)
    expect(renderedStudyPlan).toContain('<pre><code class="language-java">')
    expect(renderedStudyPlan).toContain('public class StudyPlan')

    vi.mocked(assessmentApi.getAttempt).mockResolvedValue({
      id: 'attempt-2',
      quizId: 'quiz-2',
      score: 50,
      status: 'GRADED',
      warning: null,
      reviewProgress: null,
      results: [
        {
          questionId: 'q-choice',
          type: 'SINGLE_CHOICE',
          questionText: sampleQuestion,
          knowledgePoint: '源文件名必须与 public 类名一致',
          correct: false,
          score: 0,
          evaluationMethod: 'DETERMINISTIC',
          selectedAnswers: ['A'],
          correctAnswers: ['B'],
          explanation: '使用 `javac RentalQuote.java` 编译即可。',
        },
        {
          questionId: 'q-code-2',
          type: 'CODING',
          questionText: studyPlanQuestion,
          knowledgePoint: '关键字规范与注释写法',
          correct: false,
          score: 39,
          evaluationMethod: 'AI_EVALUATED',
          codeAnswer: 'public class StudyPlan {}',
          referenceAnswer: 'public class StudyPlan {}',
          explanation: '修改变量名并补全单行注释。',
        },
      ],
    } as never)

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/attempts/:id', component: AttemptView }],
    })
    await router.push('/attempts/attempt-2')
    await router.isReady()

    const wrapper = mount(AttemptView, {
      global: { plugins: [createPinia(), router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('评分方式：客观判分')
    expect(wrapper.text()).toContain('评分方式：AI 评分')
    expect(wrapper.text()).not.toContain('DETERMINISTIC')
    expect(wrapper.text()).not.toContain('AI_EVALUATED')

    const questionBlocks = wrapper.findAll('[data-testid="result-question"]')
    expect(questionBlocks).toHaveLength(2)
    expect(questionBlocks[0].findAll('pre code').length).toBe(2)
    expect(questionBlocks[0].find('p code').text()).toBe('javac CarRental.java')
    expect(questionBlocks[1].findAll('pre code').length).toBe(1)

    const explanationBox = wrapper.get('.explanation-box')
    expect(explanationBox.text()).toContain('答案解析')
    expect(explanationBox.find('code').text()).toBe('javac RentalQuote.java')
  })
})
