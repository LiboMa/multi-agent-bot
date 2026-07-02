import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, it, expect } from 'vitest'
import { CitationPanel } from '../CitationPanel'
import type { SourceCitation } from '../../types'

const mockCitations: SourceCitation[] = [
  {
    doc_id: 'doc-1',
    file_name: 'user-manual.pdf',
    page: 12,
    section: 'Calibration',
    snippet: 'Insert the calibration strip into the meter.',
  },
  {
    doc_id: 'doc-2',
    file_name: 'faq.pdf',
    page: null,
    section: null,
    snippet: 'Calibration is recommended every 7 days.',
  },
]

describe('CitationPanel', () => {
  it('renders nothing when citations array is empty', () => {
    const { container } = render(<CitationPanel citations={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders sources button when citations are present', () => {
    render(<CitationPanel citations={mockCitations} />)
    expect(screen.getByText('Sources (2)')).toBeInTheDocument()
  })

  it('expands citations on click', async () => {
    const user = userEvent.setup()
    render(<CitationPanel citations={mockCitations} />)

    expect(screen.queryByTestId('citation-list')).not.toBeInTheDocument()

    await user.click(screen.getByText('Sources (2)'))

    expect(screen.getByTestId('citation-list')).toBeInTheDocument()
    expect(screen.getByText('user-manual.pdf')).toBeInTheDocument()
    expect(screen.getByText('faq.pdf')).toBeInTheDocument()
    expect(
      screen.getByText('Insert the calibration strip into the meter.')
    ).toBeInTheDocument()
  })

  it('collapses citations on second click', async () => {
    const user = userEvent.setup()
    render(<CitationPanel citations={mockCitations} />)

    await user.click(screen.getByText('Sources (2)'))
    expect(screen.getByTestId('citation-list')).toBeInTheDocument()

    await user.click(screen.getByText('Sources (2)'))
    expect(screen.queryByTestId('citation-list')).not.toBeInTheDocument()
  })

  it('displays page and section when available', async () => {
    const user = userEvent.setup()
    render(<CitationPanel citations={mockCitations} />)

    await user.click(screen.getByText('Sources (2)'))

    expect(screen.getByText(/Page 12/)).toBeInTheDocument()
    // Section is rendered inside a span as " - {section}" with separate text nodes
    const items = screen.getAllByRole('listitem')
    expect(items[0].textContent).toContain('Calibration')
    expect(items[0].textContent).toContain('Page 12')
  })

  it('matches snapshot', async () => {
    const user = userEvent.setup()
    const { container } = render(<CitationPanel citations={mockCitations} />)

    await user.click(screen.getByText('Sources (2)'))

    expect(container).toMatchSnapshot()
  })
})
