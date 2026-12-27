export function ingredientPath({ nodes = [], edges = [] } = {}) {
  const drugs = nodes.filter((node) => node.type === 'Drug')
  const ingredients = nodes.filter((node) => node.type === 'Ingredient')
  if (drugs.length !== 2 || ingredients.length !== 2 || nodes.length !== 4 || edges.length !== 3) return null

  const links = drugs.map((drug) => edges.find((edge) => edge.source === drug.id && edge.directed))
  const mapped = links.map((link) => ingredients.find((item) => item.id === link?.target))
  const [first, second] = mapped
  if (!first || !second || first.id === second.id) return null
  const interaction = edges.find((edge) => !edge.directed && (
    (edge.source === first.id && edge.target === second.id) ||
    (edge.source === second.id && edge.target === first.id)
  ))
  if (!interaction) return null

  return {
    relation: interaction.label || '成分相互作用',
    branches: drugs.map((drug, index) => {
      const ingredient = mapped[index]
      const name = ingredient.label || ingredient.id
      const code = name.match(/（(DDInter\d+)）$/)?.[1] ||
        (/^DDInter\d+$/.test(ingredient.id) ? ingredient.id : '')
      return {
        drug: drug.label || drug.id,
        link: links[index].label || '含有成分',
        ingredient: name.replace(/（DDInter\d+）$/, ''),
        code,
      }
    }),
  }
}
