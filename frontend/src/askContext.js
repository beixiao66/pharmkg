export const HISTORY_TURNS = 6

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
      || (turn.meta?.restored && turn.meta.evidence))
    if (!usable) break
    context.unshift({ question: turn.question, answer: turn.answer })
  }
  return context
}
