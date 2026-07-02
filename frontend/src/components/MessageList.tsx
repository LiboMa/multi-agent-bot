import type { Message } from '../types'
import { CitationPanel } from './CitationPanel'
import { AgentModelDisplay } from './AgentModelDisplay'

interface MessageListProps {
  messages: Message[]
  loading?: boolean
}

export function MessageList({ messages, loading = false }: MessageListProps) {
  return (
    <div className="message-list" role="log" aria-label="Chat messages">
      {messages.map((message) => (
        <div
          key={message.id}
          className={`message message-${message.role}`}
          data-testid={`message-${message.role}`}
        >
          <div className="message-content">{message.content}</div>
          {message.role === 'system' && message.citations && (
            <CitationPanel citations={message.citations} />
          )}
          {message.role === 'system' &&
            message.agents_used &&
            message.models_used && (
              <AgentModelDisplay
                agentsUsed={message.agents_used}
                modelsUsed={message.models_used}
              />
            )}
        </div>
      ))}
      {loading && (
        <div className="message-loading" data-testid="loading-indicator">
          <span className="loading-dots">Thinking...</span>
        </div>
      )}
    </div>
  )
}
