export const HISTORY_TURNS = 6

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
