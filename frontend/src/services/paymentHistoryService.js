const PAYMENT_HISTORY_KEY = 'smartpay_payment_history'

// Store only fields required by the frontend history and fraud screens.
function sanitizePayment(payment) {
  if (!payment || typeof payment !== 'object' || Array.isArray(payment)) {
    throw new Error('Invalid payment record.')
  }

  const allowedFields = [
    'id',
    'transaction_id',
    'amount',
    'currency',
    'payment_method',
    'gateway_transaction_id',
    'status',
    'fraud_score',
    'risk_level',
  ]

  const sanitizedPayment = {}

  for (const field of allowedFields) {
    if (payment[field] !== undefined) {
      sanitizedPayment[field] = payment[field]
    }
  }

  if (sanitizedPayment.id === undefined) {
    throw new Error('Payment ID is required.')
  }

  return sanitizedPayment
}

// Get locally saved payment records and migrate older records.
export function getPaymentHistory() {
  try {
    const history = localStorage.getItem(PAYMENT_HISTORY_KEY)
    const parsedHistory = history ? JSON.parse(history) : []

    if (!Array.isArray(parsedHistory)) {
      return []
    }

    const sanitizedHistory = parsedHistory
      .filter(
        (payment) =>
          payment &&
          typeof payment === 'object' &&
          !Array.isArray(payment) &&
          payment.id !== undefined,
      )
      .map((payment) => sanitizePayment(payment))

    // Rewrite legacy records without unnecessary fields such as user_id.
    if (JSON.stringify(sanitizedHistory) !== JSON.stringify(parsedHistory)) {
      try {
        localStorage.setItem(
          PAYMENT_HISTORY_KEY,
          JSON.stringify(sanitizedHistory),
        )
      } catch (error) {
        console.error('Unable to migrate stored payment history:', error)
      }
    }

    return sanitizedHistory
  } catch (error) {
    console.error('Unable to read payment history:', error)
    return []
  }
}

// Save a newly created payment or update an existing payment.
export function savePaymentToHistory(payment) {
  try {
    const sanitizedPayment = sanitizePayment(payment)
    const history = getPaymentHistory()

    const existingIndex = history.findIndex(
      (item) => String(item.id) === String(sanitizedPayment.id),
    )

    let updatedHistory

    if (existingIndex !== -1) {
      updatedHistory = [...history]
      updatedHistory[existingIndex] = {
        ...updatedHistory[existingIndex],
        ...sanitizedPayment,
      }
    } else {
      updatedHistory = [sanitizedPayment, ...history]
    }

    localStorage.setItem(
      PAYMENT_HISTORY_KEY,
      JSON.stringify(updatedHistory),
    )

    return updatedHistory
  } catch {
    console.error('Unable to save payment history.')
    throw new Error('Payment history could not be saved.')
  }
}

// Update payment details after backend verification.
export function updatePaymentInHistory(payment) {
  return savePaymentToHistory(payment)
}