import { Lexer, type Token, type MarkedToken, type Tokens } from 'marked'
import { defineComponent, h, type VNodeChild, type PropType } from 'vue'
import { objectTextParts } from '../agentPresentation'

// Only trusted business objects have links, rendered by AgentAnswer and AgentEvidence.
// Provider HTML, image URLs and markdown links remain inert Vue text.
function blocks(tokens: Token[], aliases: ReadonlyMap<string, string>, depth = 0): VNodeChild[] {
  if (depth > 16) return tokens.map((t) => t.raw)
  const nested = (items: Token[]) => blocks(items, aliases, depth + 1)
  const row = (cells: Tokens.TableCell[], tag: 'th' | 'td') =>
    h(
      'tr',
      cells.map((cell) => h(tag, nested(cell.tokens))),
    )
  return tokens.map((item): VNodeChild => {
    const t = item as MarkedToken
    switch (t.type) {
      case 'strong':
      case 'em':
      case 'del':
      case 'blockquote':
        return h(t.type, nested(t.tokens))
      case 'heading':
        return h('h4', nested(t.tokens))
      case 'paragraph':
        return h(tokens.length === 1 ? 'span' : 'p', nested(t.tokens))
      case 'code':
        return h('pre', [h('code', t.text)])
      case 'codespan':
        return h('code', t.text)
      case 'br':
      case 'hr':
        return h(t.type)
      case 'space':
        return null
      case 'text':
        return t.tokens
          ? nested(t.tokens)
          : objectTextParts(t.text, aliases).map((part) =>
              aliases.has(part) ? h('span', { title: part }, aliases.get(part)!) : part,
            )
      case 'escape':
        return t.text
      case 'list':
        return h(
          t.ordered ? 'ol' : 'ul',
          t.items.map((entry) => h('li', nested(entry.tokens))),
        )
      case 'table':
        return h('div', { class: 'agent-table-wrap' }, [
          h('table', [
            h('thead', [row(t.header, 'th')]),
            h(
              'tbody',
              t.rows.map((cells) => row(cells, 'td')),
            ),
          ]),
        ])
      default:
        return t.raw
    }
  })
}

export default defineComponent({
  name: 'AgentMarkdown',
  props: {
    text: { type: String, required: true },
    aliases: { type: Map as PropType<ReadonlyMap<string, string>>, required: true },
  },
  setup(props) {
    return () => {
      try {
        return h(
          'div',
          { class: 'agent-markdown' },
          blocks(Lexer.lex(props.text, { gfm: true, breaks: true }), props.aliases),
        )
      } catch {
        return h('div', { class: 'agent-markdown' }, props.text)
      }
    }
  },
})
