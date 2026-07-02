import { useState } from 'react'

interface ChatInputProps {
  onSend: (message: string) => void
  disabled?: boolean
}

export function ChatInput({ onSend, disabled = false }: ChatInputProps) {
  const [input, setInput] = useState('')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = input.trim()
    if (trimmed === '') return
    onSend(trimmed)
    setInput('')
  }

  return (
    <form className="chat-input" onSubmit={handleSubmit} data-testid="chat-input-form">
      <input
        type="text"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        placeholder="Type your question..."
        disabled={disabled}
        aria-label="Message input"
        data-testid="chat-input"
      />
      <button type="submit" disabled={disabled || input.trim() === ''} data-testid="send-button">
        Send
      </button>
    </form>
  )
}
