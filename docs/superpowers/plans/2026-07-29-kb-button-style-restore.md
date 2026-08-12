# 多知识库管理按钮样式恢复 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 将“多知识库管理”里的操作按钮恢复为项目全局原本的蓝色按钮样式，同时不改变现有选择、重命名和删除行为。

**架构：** 只改前端知识库列表组件的局部样式，不动全局 `button` 样式。`KnowledgeBaseList` 目前用内联样式覆盖了按钮外观，因此修复点是删除这层覆盖，让按钮回到全局样式，再用测试和浏览器检查确认视觉回归。

**技术栈：** React、TypeScript、Vite、Vitest、Testing Library、@testing-library/jest-dom。

---

## 将要修改的文件

- 修改：`frontend/src/components/knowledge-base/KnowledgeBaseList.tsx`
  - 删除按钮上的白底、细边框、红字等内联外观覆盖。
  - 保留必要的按钮间距，让布局不挤在一起。
- 修改：`frontend/tests/knowledge-base.test.tsx`
  - 增加一个回归测试，确认“多知识库管理”里的按钮不再携带旧的白底细边框外观。
- 参考：`frontend/src/styles/global.css`
  - 这里保留全局按钮样式，不修改。

## 任务 1：先补回归测试

**文件：**
- 修改：`frontend/tests/knowledge-base.test.tsx`

- [ ] **步骤 1：编写会失败的测试**

```tsx
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { KnowledgeBaseList } from '../src/components/knowledge-base/KnowledgeBaseList';

describe('knowledge base list buttons', () => {
  it('does not keep the old white button styling on action buttons', () => {
    render(
      <KnowledgeBaseList
        items={[{ id: 'kb-1', name: '研究中心', document_count: 1 }]}
        selected="kb-1"
        onDelete={() => {}}
        onSelect={() => {}}
        onRename={() => {}}
      />
    );

    const renameButton = screen.getByRole('button', { name: '✏️' });
    const deleteButton = screen.getByRole('button', { name: '删除' });

    expect(renameButton).not.toHaveStyle({ background: '#fff', border: '1px solid #d1d5db' });
    expect(deleteButton).not.toHaveStyle({ background: '#fff', border: '1px solid #fca5a5', color: '#dc2626' });
  });
});
```

- [ ] **步骤 2：运行测试并确认失败**

运行：`cd /root/autodl-tmp/my-rag/frontend && npm test -- --run tests/knowledge-base.test.tsx -t "does not keep the old white button styling on action buttons"`
预期：FAIL。当前组件仍然给按钮塞了白底细边框和红色删除样式。

## 任务 2：移除局部按钮覆盖样式

**文件：**
- 修改：`frontend/src/components/knowledge-base/KnowledgeBaseList.tsx`

- [ ] **步骤 1：做最小实现修改**

把操作按钮改成只保留全局按钮样式，去掉基础样式常量：

```tsx
<span style={{ width: 100, textAlign: 'right', paddingRight: 4 }} onClick={e => e.stopPropagation()}>
  <button onClick={() => startRename(item.id, item.name)}>✏️</button>
  <button onClick={() => onDelete(item.id)} style={{ marginLeft: 4 }}>删除</button>
</span>
```

- [ ] **步骤 2：运行刚才的回归测试**

运行：`cd /root/autodl-tmp/my-rag/frontend && npm test -- --run tests/knowledge-base.test.tsx`
预期：PASS。

- [ ] **步骤 3：确认页面仍可用**

在浏览器里打开 `http://localhost:5173/#/knowledge-bases`，确认：
- “多知识库管理”里的按钮恢复成蓝底白字的全局样式。
- 点击“✏️”仍然进入重命名流程。
- 点击“删除”仍然删除对应知识库。

## 任务 3：最终验证

**文件：**
- 仅执行验证命令，不修改文件。

- [ ] **步骤 1：运行前端构建**

运行：`cd /root/autodl-tmp/my-rag/frontend && npm run build`
预期：构建成功，无样式或类型错误。

- [ ] **步骤 2：复查样式范围**

再次检查 `http://localhost:5173/#/knowledge-bases`，确认只有“多知识库管理”的操作按钮恢复为全局蓝色按钮，文件列表和其它页面按钮不受影响。

## 执行方式

- 如果你想让我直接在当前会话里顺序执行这些步骤，我会用 **内联执行**。
- 如果你想让我把每个任务拆给子代理并带检查点，我会用 **子代理驱动**。
