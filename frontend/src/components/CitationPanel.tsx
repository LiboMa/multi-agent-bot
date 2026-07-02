import { useState } from 'react'
import type { SourceCitation } from '../types'

interface CitationPanelProps {
  citations: SourceCitation[]
}

export function CitationPanel({ citations }: CitationPanelProps) {
  const [expanded, setExpanded] = useState(false)

  if (citations.length === 0) {
    return null
  }

  return (
    <div className="citation-panel" data-testid="citation-panel">
      <button
        className="citation-toggle"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        Sources ({citations.length})
      </button>
      {expanded && (
        <ul className="citation-list" data-testid="citation-list">
          {citations.map((citation, index) => (
            <li key={`${citation.doc_id}-${index}`} className="citation-item">
              <strong>{citation.file_name}</strong>
              {citation.page != null && <span> - Page {citation.page}</span>}
              {citation.section && <span> - {citation.section}</span>}
              <p className="citation-snippet">{citation.snippet}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
