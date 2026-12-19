export const PROJECT_PROMPT_EXAMPLES = [
  {
    label: "广州办公楼 · 减少西晒并保持采光",
    prompt: "广州办公楼西向立面，希望减少西晒，同时保持良好采光。",
  },
  {
    label: "上海教学楼 · 平衡遮阳效果与成本",
    prompt: "上海教学楼南向立面，希望在保证教室采光的同时，平衡遮阳效果和全生命周期成本。",
  },
  {
    label: "深圳商业建筑 · 优先降低能耗与碳排放",
    prompt: "深圳商业建筑西南向立面，希望优先降低运行能耗和全生命周期碳排放。",
  },
];

export const DEMO_OPTIMIZATION_GUIDES = [
  {
    strategy: "single-lcce",
    label: "LCCE 最优",
    description: "优先降低全生命周期碳排放",
    prompt: "以全生命周期碳排放最低为目标优化西向遮阳方案",
  },
  {
    strategy: "single-lcc",
    label: "LCC 最优",
    description: "优先降低全生命周期成本",
    prompt: "以全生命周期成本最低为目标优化西向遮阳方案",
  },
  {
    strategy: "single-sda",
    label: "sDA 最优",
    description: "优先提高空间日照自主率",
    prompt: "以空间日照自主率最高为目标优化西向遮阳方案",
  },
  {
    strategy: "balanced",
    label: "多目标综合平衡",
    description: "兼顾碳排放、成本与自然采光",
    prompt: "综合平衡全生命周期碳排放、成本与空间日照自主率",
  },
];
