import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import { MessageList } from '../MessageList'
import type { Message } from '../../types'

const mockMessages: Message[] = [
  {
    id: '1',
    role: 'user',
    content: 'How do I calibrate my glucose meter?',
  },
  {
    id: '2',
    role: 'system',
    content: 'To calibrate your glucose meter, follow these steps...',
    citations: [
      {
        doc_id: 'doc-1',
        file_name: 'user-manual.pdf',
        page: 12,
        section: 'Calibration',
        snippet: 'Insert the calibration strip...',
      },
    ],
    agents_used: ['retrieval', 'response'],
    models_used: { retrieval: 'gpt-4', response: 'gpt-4' },
  },
]

describe('MessageList', () => {
  it('renders user and system messages with distinct styles', () => {
    render(<MessageList messages={mockMessages} />)

    const userMessages = screen.getAllByTestId('message-user')
    const systemMessages = screen.getAllByTestId('message-system')

    expect(userMessages).toHaveLength(1)
    expect(systemMessages).toHaveLength(1)
    expect(userMessages[0]).toHaveTextContent('How do I calibrate my glucose meter?')
    expect(systemMessages[0]).toHaveTextContent(
      'To calibrate your glucose meter, follow these steps...'
    )
  })

  it('shows loading indicator when loading is true', () => {
    render(<MessageList messages={[]} loading={true} />)

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument()
    expect(screen.getByText('Thinking...')).toBeInTheDocument()
  })

  it('does not show loading indicator when loading is false', () => {
    render(<MessageList messages={[]} loading={false} />)

    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument()
  })

  it('renders an empty list when no messages', () => {
    render(<MessageList messages={[]} />)

    const log = screen.getByRole('log')
    expect(log).toBeInTheDocument()
    expect(screen.queryByTestId('message-user')).not.toBeInTheDocument()
    expect(screen.queryByTestId('message-system')).not.toBeInTheDocument()
  })

  it('matches snapshot', () => {
    const { container } = render(
      <MessageList messages={mockMessages} loading={true} />
    )
    expect(container).toMatchSnapshot()
  })
})
