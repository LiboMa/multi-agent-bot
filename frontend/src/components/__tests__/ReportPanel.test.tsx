import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, it, expect, vi } from 'vitest'
import { ReportPanel } from '../ReportPanel'
import type { ConsultationReport } from '../../types'

const mockReport: ConsultationReport = {
  session_id: 'session-123',
  questions: ['How to calibrate?', 'When to replace strips?'],
  advice_points: [
    'Calibrate every 7 days',
    'Replace strips after expiry date',
  ],
  citations: [
    {
      doc_id: 'doc-1',
      file_name: 'manual.pdf',
      page: 5,
      section: 'Maintenance',
      snippet: 'Regular calibration ensures accuracy.',
    },
  ],
  disclaimer:
    'This is not medical advice. Consult a healthcare professional.',
}

describe('ReportPanel', () => {
  it('renders the generate report button', () => {
    const onGenerateReport = vi.fn()
    render(<ReportPanel onGenerateReport={onGenerateReport} />)

    expect(screen.getByTestId('generate-report-btn')).toBeInTheDocument()
    expect(screen.getByText('Generate Report')).toBeInTheDocument()
  })

  it('displays report with all 4 sections on success', async () => {
    const user = userEvent.setup()
    const onGenerateReport = vi.fn().mockResolvedValue(mockReport)

    render(<ReportPanel onGenerateReport={onGenerateReport} />)

    await user.click(screen.getByText('Generate Report'))

    await waitFor(() => {
      expect(screen.getByTestId('report-content')).toBeInTheDocument()
    })

    expect(screen.getByTestId('report-questions')).toBeInTheDocument()
    expect(screen.getByTestId('report-advice')).toBeInTheDocument()
    expect(screen.getByTestId('report-citations')).toBeInTheDocument()
    expect(screen.getByTestId('report-disclaimer')).toBeInTheDocument()

    expect(screen.getByText('How to calibrate?')).toBeInTheDocument()
    expect(screen.getByText('Calibrate every 7 days')).toBeInTheDocument()
    expect(
      screen.getByText(
        'This is not medical advice. Consult a healthcare professional.'
      )
    ).toBeInTheDocument()
  })

  it('displays error message on failure', async () => {
    const user = userEvent.setup()
    const onGenerateReport = vi
      .fn()
      .mockRejectedValue(new Error('Network error'))

    render(<ReportPanel onGenerateReport={onGenerateReport} />)

    await user.click(screen.getByText('Generate Report'))

    await waitFor(() => {
      expect(screen.getByTestId('report-error')).toBeInTheDocument()
    })

    expect(screen.getByText('Network error')).toBeInTheDocument()
  })

  it('shows generating state while loading', async () => {
    const user = userEvent.setup()
    const onGenerateReport = vi.fn(
      () => new Promise<ConsultationReport>(() => {})
    )

    render(<ReportPanel onGenerateReport={onGenerateReport} />)

    await user.click(screen.getByText('Generate Report'))

    expect(screen.getByText('Generating...')).toBeInTheDocument()
    expect(screen.getByTestId('generate-report-btn')).toBeDisabled()
  })

  it('matches snapshot with report displayed', async () => {
    const user = userEvent.setup()
    const onGenerateReport = vi.fn().mockResolvedValue(mockReport)

    const { container } = render(
      <ReportPanel onGenerateReport={onGenerateReport} />
    )

    await user.click(screen.getByText('Generate Report'))

    await waitFor(() => {
      expect(screen.getByTestId('report-content')).toBeInTheDocument()
    })

    expect(container).toMatchSnapshot()
  })
})
