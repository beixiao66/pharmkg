export const HISTORY_TURNS = 6

export function choiceState(turns, index) {
  const turn = turns[index]
  const meta = turn?.meta
  if (!meta) return null
  if (meta.confirmed_names?.length) return 'confirmed'
  const legacy = meta.restored && !meta.step && turn.answer.includes('在图谱里对应多个条目')
  if (meta.step !== '澄清' && !legacy) return null
  if (index !== turns.length - 1) return 'closed'
  if (legacy) return 'reload'
  if (meta.drug_groups?.length) return 'groups'
  return meta.drug_candidates?.length >= 2 ? 'pair' : 'pending'
}

export function confirmedQuestion(text, groups, selected, fixed = []) {
  const chars = Array.from(text)
  const names = new Set(fixed)
  for (let index = groups.length - 1; index >= 0; index--) {
    const { start, end, term, options } = groups[index]
    const choice = selected[index]
    if (!options.includes(choice) || names.has(choice) || chars.slice(start, end).join('') !== term) return ''
    names.add(choice)
    chars.splice(start, end - start, choice)
  }
  return chars.join('')
}

export function buildHistory(turns, limit = HISTORY_TURNS) {
  const context = []
  for (let index = turns.length - 1; index >= 0 && context.length < limit; index -= 1) {
    const turn = turns[index]
    const usable = turn.answer && (turn.meta?.step === 'ok'
      || (turn.meta?.restored && !turn.meta.step && turn.meta.evidence))
    if (!usable) break
    context.unshift({ question: turn.question, answer: turn.answer })
  }
  return context
}
