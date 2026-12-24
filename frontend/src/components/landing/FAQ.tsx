import { useState } from 'react'
import { Link } from 'react-router-dom'
import { freeVsProSummary } from '@/lib/plan-limits'

/**
 * What a first visit asks; /faq answers everything else.
 * Shared with LandingPage FAQ schema so visible copy and JSON-LD stay in sync.
 */
export const LANDING_FAQS = [
  {
    question: 'What is FitCheck AI?',
    answer:
      'FitCheck AI is an AI virtual closet and outfit planner. Photograph your clothes to build a digital wardrobe, then get weather-aware outfit ideas, virtual try-on, AI photoshoots, and wardrobe analytics from the clothes you already own. It runs on web, iOS, and Android.',
  },
  {
    question: 'How does AI wardrobe extraction work?',
    answer:
      'Upload a photo of your clothes: single pieces, a flat lay, a hang or a pile. FitCheck identifies each item, extracts colors, categorizes it (tops, bottoms, shoes, and more), and adds style tags. Review the extracted details before saving. Multi-item photos and batch uploads are supported in the app.',
  },
  {
    question: 'Is FitCheck AI free?',
    answer: freeVsProSummary(),
  },
  {
    question: 'How does the first month of Pro free work?',
    answer:
      'Every new account can claim its first month of Pro free. No credit card is required. Sign up through the offer link (or enter the code at signup) and Pro is applied to your account. After the free month, the account returns to the Free plan unless you choose to upgrade, so nothing is charged automatically.',
  },
  {
    question: 'Is my wardrobe data private?',
    answer:
      'Yes. Photos and wardrobe data are encrypted in transit and at rest. We do not sell your data. You can delete your account and data at any time. Full details: https://fitcheckaiapp.com/privacy.',
  },
]

function FAQItem({
  index,
  question,
  answer,
  defaultOpen = false,
}: {
  index: number
  question: string
  answer: string
  defaultOpen?: boolean
}) {
  const [isOpen, setIsOpen] = useState(defaultOpen)
  const num = String(index + 1).padStart(2, '0')
  const triggerId = `landing-faq-btn-${index}`
  const panelId = `landing-faq-panel-${index}`

  return (
    <li className="cp-faq-item" data-open={isOpen}>
      <button
        id={triggerId}
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={() => setIsOpen((v) => !v)}
        className="cp-faq-btn"
      >
        <span className="cp-faq-n">{num}</span>
        <span className="cp-faq-q">{question}</span>
        <span className="cp-pm" aria-hidden="true">
          {isOpen ? '−' : '+'}
        </span>
      </button>
      <div
        id={panelId}
        role="region"
        aria-labelledby={triggerId}
        className="cp-faq-a"
        ref={(el) => {
          if (el) {
            const panel = el as HTMLDivElement & { inert: boolean }
            panel.inert = !isOpen
          }
        }}
      >
        <div>
          <div className="cp-faq-body space-y-2">
            <p>{answer}</p>
            {question.includes('private') && (
              <p className="text-sm font-semibold">
                <Link to="/privacy" className="text-[var(--cp-orange-deep)] underline">
                  Privacy Policy
                </Link>
              </p>
            )}
          </div>
        </div>
      </div>
    </li>
  )
}

export default function FAQ() {
  return (
    <section
      id="faq"
      aria-labelledby="faq-heading"
      className="cp-wrap cp-sec"
    >
      <p className="cp-eyebrow">FAQ</p>
      <h2 id="faq-heading" className="cp-h2">
        Questions, answered.
      </h2>
      <p className="cp-sub">
        The five things people ask first.
      </p>

      <ol className="cp-faq">
        {LANDING_FAQS.map((faq, index) => (
          <FAQItem key={faq.question} index={index} defaultOpen={index === 0} {...faq} />
        ))}
      </ol>
      <p className="mt-6 text-center">
        <Link
          to="/faq"
          className="inline-flex min-h-11 items-center font-bold text-[var(--cp-orange-deep)] underline underline-offset-4"
        >
          Open the full FAQ →
        </Link>
      </p>
    </section>
  )
}
