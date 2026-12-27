import { levelLabel } from './labels.js'

const LEVELS = ['Major', 'Moderate', 'Minor', 'Unknown']
const SOURCES = { ddinter: 'DDInter', insert: '说明书抽取', opencmkg: 'OpenCMKG' }

export function summarizeEvidence(meta) {
  const evidence = meta?.evidence || {}
  const interaction = evidence.interaction || {}
  const edges = evidence.edges || []
  const level = LEVELS.find((item) => edges.some((edge) => edge.props?.level === item))
  const rawSource = interaction.source || edges.find((edge) => edge.props?.source)?.props.source
  const status = interaction.interaction_status
  const method = status === 'same_ingredient' ? '两种药品含有相同有效成分'
    : interaction.match_method === 'direct' ? '药品节点的直接记录'
      : interaction.match_method === 'ingredient' ? '按有效成分匹配，属于成分间记录' : ''
  return {
    level: interaction.level_label || (level ? levelLabel(level) : ''),
    source: rawSource ? SOURCES[String(rawSource).toLowerCase()] || String(rawSource) : '',
    method,
    warning: meta?.evidence_consistent === false || meta?.faithful === false
      ? '回答与依据的一致性尚未确认，请谨慎参考。' : '',
  }
}
