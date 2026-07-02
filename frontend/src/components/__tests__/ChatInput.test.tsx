import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, it, expect, vi } from 'vitest'
import { ChatInput } from '../ChatInput'

describe('ChatInput', () => {
  it('renders input and send button', () => {
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    expect(screen.getByTestId('chat-input')).toBeInTheDocument()
    expect(screen.getByTestId('send-button')).toBeInTheDocument()
  })

  it('calls onSend with trimmed message on submit', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    const input = screen.getByTestId('chat-input')
    await user.type(input, 'Hello world')
    await user.click(screen.getByTestId('send-button'))

    expect(onSend).toHaveBeenCalledWith('Hello world')
  })

  it('clears input after sending', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    const input = screen.getByTestId('chat-input')
    await user.type(input, 'Hello world')
    await user.click(screen.getByTestId('send-button'))

    expect(input).toHaveValue('')
  })

  it('does not send empty messages', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    await user.click(screen.getByTestId('send-button'))

    expect(onSend).not.toHaveBeenCalled()
  })

  it('does not send whitespace-only messages', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    const input = screen.getByTestId('chat-input')
    await user.type(input, '   ')
    await user.click(screen.getByTestId('send-button'))

    expect(onSend).not.toHaveBeenCalled()
  })

  it('disables input and button when disabled prop is true', () => {
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} disabled={true} />)

    expect(screen.getByTestId('chat-input')).toBeDisabled()
    expect(screen.getByTestId('send-button')).toBeDisabled()
  })

  it('submits on Enter key press', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<ChatInput onSend={onSend} />)

    const input = screen.getByTestId('chat-input')
    await user.type(input, 'Hello{Enter}')

    expect(onSend).toHaveBeenCalledWith('Hello')
  })
})
