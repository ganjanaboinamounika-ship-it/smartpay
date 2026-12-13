import { useEffect, useState } from 'react'
import { ShieldCheck, CreditCard, Activity, Wallet } from 'lucide-react'
import DashboardLayout from '../../components/layout/DashboardLayout'
import api, { getApiErrorMessage } from '../../services/api'

function Dashboard() {
  const [wallet, setWallet] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    let isActive = true

    async function fetchWalletBalance() {
      setLoading(true)
      setError('')

      try {
        const response = await api.get('/wallet/balance')

        if (isActive) {
          setWallet(response.data)
        }
      } catch (requestError) {
        if (isActive) {
          setError(
            getApiErrorMessage(
              requestError,
              'Unable to load wallet balance. Please try again.',
            ),
          )
        }
      } finally {
        if (isActive) {
          setLoading(false)
        }
      }
    }

    fetchWalletBalance()

    return () => {
      isActive = false
    }
  }, [retryCount])

  const formattedBalance = wallet
    ? Number.isFinite(Number(wallet.balance))
      ? new Intl.NumberFormat('en-IN', {
          style: 'currency',
          currency: wallet.currency || 'INR',
        }).format(Number(wallet.balance))
      : 'Balance unavailable'
    : null

  const walletReference = wallet?.wallet_reference
  const maskedReference =
    typeof walletReference === 'string' && walletReference.length > 4
      ? `••••${walletReference.slice(-4)}`
      : walletReference || 'Not available'

  return (
    <DashboardLayout>
      <div>
        <div>
          <h1 className="text-3xl font-bold">Dashboard Overview</h1>
          <p className="mt-2 text-sm text-slate-400">
            Welcome to your SmartPay payment management workspace.
          </p>
        </div>

        <div className="mt-8 rounded-2xl border border-emerald-500/20 bg-emerald-500/5 p-5">
          <div className="flex items-center gap-3">
            <ShieldCheck className="text-emerald-400" size={24} />
            <div>
              <h2 className="font-semibold text-emerald-400">
                Authentication Protected
              </h2>
              <p className="mt-1 text-sm text-slate-400">
                You have successfully accessed the protected dashboard.
              </p>
            </div>
          </div>
        </div>

        <div className="mt-8 rounded-2xl border border-indigo-500/30 bg-indigo-500/5 p-6">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-indigo-500/10 p-3">
              <Wallet className="text-indigo-400" size={26} />
            </div>
            <div>
              <h2 className="font-semibold text-white">Wallet Balance</h2>
              <p className="text-sm text-slate-400">
                Your SmartPay wallet overview
              </p>
            </div>
          </div>

          {loading ? (
            <p className="mt-6 text-sm text-slate-400">
              Loading wallet balance...
            </p>
          ) : error ? (
            <div className="mt-6">
              <p className="text-sm text-red-400">{error}</p>
              <button
                type="button"
                onClick={() => setRetryCount((count) => count + 1)}
                className="mt-3 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
              >
                Retry
              </button>
            </div>
          ) : (
            <div className="mt-6">
              <p className="text-sm text-slate-400">Available Balance</p>
              <p className="mt-2 text-3xl font-bold text-white">
                {formattedBalance}
              </p>

              <div className="mt-5 grid gap-4 border-t border-slate-700 pt-4 sm:grid-cols-2">
                <div>
                  <p className="text-xs text-slate-400">Wallet Status</p>
                  <p className="mt-1 text-sm font-medium text-emerald-400">
                    {wallet.status || 'Not available'}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-slate-400">Wallet Reference</p>
                  <p className="mt-1 text-sm font-medium text-slate-200">
                    {maskedReference}
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="mt-8 grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
            <CreditCard className="text-indigo-400" size={25} />
            <h3 className="mt-5 font-semibold">Payment Management</h3>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              Create and verify simulated payment transactions.
            </p>
            <p className="mt-4 text-xs text-slate-500">
              Payment module coming next
            </p>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
            <ShieldCheck className="text-emerald-400" size={25} />
            <h3 className="mt-5 font-semibold">Fraud Detection</h3>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              Review transaction risk scores and risk levels.
            </p>
            <p className="mt-4 text-xs text-slate-500">
              Fraud module coming soon
            </p>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
            <Activity className="text-purple-400" size={25} />
            <h3 className="mt-5 font-semibold">Webhook Monitoring</h3>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              Manage webhook endpoints and delivery attempts.
            </p>
            <p className="mt-4 text-xs text-slate-500">
              Webhook module coming soon
            </p>
          </div>
        </div>

        <div className="mt-8 rounded-2xl border border-slate-800 bg-slate-900 p-6">
          <h2 className="font-semibold">System Information</h2>
          <p className="mt-3 text-sm text-slate-400">
            SmartPay is an educational payment processing and fraud
            detection simulation. No real bank transactions are processed.
          </p>
        </div>
      </div>
    </DashboardLayout>
  )
}

export default Dashboard
