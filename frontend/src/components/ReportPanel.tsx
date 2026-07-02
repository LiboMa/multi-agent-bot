import { useState } from 'react'
import type { ConsultationReport } from '../types'
import { CitationPanel } from './CitationPanel'

interface ReportPanelProps {
  onGenerateReport: () => Promise<ConsultationReport>
}

export function ReportPanel({ onGenerateReport }: ReportPanelProps) {
  const [report, setReport] = useState<ConsultationReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const handleGenerate = async () => {
    setLoading(true)
    setError(null)
    try {
      const timeoutPromise = new Promise<never>((_, reject) =>
        setTimeout(() => reject(new Error('Report generation timed out')), 30000)
      )
      const result = await Promise.race([onGenerateReport(), timeoutPromise])
      setReport(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate report')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="report-panel" data-testid="report-panel">
      <button
        onClick={handleGenerate}
        disabled={loading}
        data-testid="generate-report-btn"
      >
        {loading ? 'Generating...' : 'Generate Report'}
      </button>

      {error && (
        <div className="report-error" data-testid="report-error" role="alert">
          {error}
        </div>
      )}

      {report && (
        <div className="report-content" data-testid="report-content">
          <section data-testid="report-questions">
            <h3>Questions Discussed</h3>
            <ul>
              {report.questions.map((q, i) => (
                <li key={i}>{q}</li>
              ))}
            </ul>
          </section>

          <section data-testid="report-advice">
            <h3>Advice Points</h3>
            <ul>
              {report.advice_points.map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          </section>

          <section data-testid="report-citations">
            <h3>Citations</h3>
            <CitationPanel citations={report.citations} />
          </section>

          <section data-testid="report-disclaimer">
            <h3>Disclaimer</h3>
            <p>{report.disclaimer}</p>
          </section>
        </div>
      )}
    </div>
  )
}
