import { useState, useCallback } from 'react'
import { MessageList } from './components/MessageList'
import { ChatInput } from './components/ChatInput'
import { ReportPanel } from './components/ReportPanel'
import type { Message, ConsultationReport } from './types'
import { sendMessage, generateReport } from './api'

function generateId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`
}

function App() {
  const [messages, setMessages] = useState<Message[]>([])
  const [sessionId] = useState(() => generateId())
  const [loading, setLoading] = useState(false)

  const handleSend = useCallback(
    async (content: string) => {
      const userMessage: Message = {
        id: generateId(),
        role: 'user',
        content,
      }
      setMessages((prev) => [...prev, userMessage])
      setLoading(true)

      try {
        const response = await sendMessage(sessionId, content)
        const systemMessage: Message = {
          id: generateId(),
          role: 'system',
          content: response.answer,
          citations: response.citations,
          agents_used: response.agents_used,
          models_used: response.models_used,
          tokens: response.tokens,
        }
        setMessages((prev) => [...prev, systemMessage])
      } catch (err) {
        const errorMessage: Message = {
          id: generateId(),
          role: 'system',
          content: `Error: ${err instanceof Error ? err.message : 'Something went wrong'}`,
        }
        setMessages((prev) => [...prev, errorMessage])
      } finally {
        setLoading(false)
      }
    },
    [sessionId]
  )

  const handleGenerateReport = useCallback(async (): Promise<ConsultationReport> => {
    return generateReport(sessionId)
  }, [sessionId])

  return (
    <div className="app">
      <header className="app-header">
        <h1>Glucose Meter Assistant</h1>
      </header>
      <main className="app-main">
        <MessageList messages={messages} loading={loading} />
        <ChatInput onSend={handleSend} disabled={loading} />
        <ReportPanel onGenerateReport={handleGenerateReport} />
      </main>
    </div>
  )
}

export default App
